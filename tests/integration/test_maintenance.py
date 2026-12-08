import io,json,importlib.util
from datetime import timedelta
from pathlib import Path
import pytest
from sqlalchemy import select,text,inspect
from sqlalchemy.exc import IntegrityError
from PIL import Image
from backend.models.maintenance import MaintenanceIssue as Issue,MaintenanceEvent as Event,MaintenanceAttachment as Attachment,install_guards,TABLES
from backend.services import maintenance_service as s,maintenance_files as files,alert_service as alerts,alert_settings as prefs
from tests.alert_examples import booking,T

@pytest.fixture
def context(db_session,monkeypatch):
 monkeypatch.setattr(s,'business_today',lambda:T)
 b=booking(db_session)
 install_guards(db_session.connection());db_session.commit()
 return db_session,b

def issue(db,b,**values):
 item=s.save(db,{'title':'Grifo de prueba','property_id':b.room.property_id,**values});db.commit();return item

def economics(db):
 return {n:db.execute(text('SELECT * FROM "'+n+'"')).fetchall() for n in inspect(db.bind).get_table_names() if not n.startswith('maintenance_')}

def png():
 out=io.BytesIO();Image.new('RGB',(64,48),'steelblue').save(out,format='PNG');return out.getvalue()

def notices(db):return [a for a in alerts.calculate(db,prefs.defaults(),T)[0] if a.type=='maintenance']

def test_quick_lifecycle_alert_and_independence(context):
 db,b=context;before=economics(db);item=issue(db,b)
 assert item.state=='pending' and item.estimated_cost is None
 identity=notices(db)[0].id
 for state in ['in_progress','resolved','pending']:
  s.set_state(db,item.id,state,item.version);db.commit()
  rows=notices(db);assert len(rows)==(0 if state=='resolved' else 1)
  if rows:assert rows[0].id==identity
 assert item.resolved_on is None
 assert len(db.scalars(select(Event)).all())==4
 with pytest.raises(ValueError,match='ha cambiado'):s.set_state(db,item.id,'resolved',1)
 db.rollback();assert economics(db)==before

def test_costs_links_and_validation(context):
 db,b=context;other=booking(db,name='Otra persona sintética');before=economics(db)
 item=issue(db,b,room_id=b.room_id,tenant_id=b.parties[0].person_id,estimated_cost='12.50',final_cost='0')
 assert str(item.estimated_cost)=='12.50'
 for values in [{'room_id':other.room_id},{'tenant_id':other.parties[0].person_id},{'expense_id':'999999'},{'estimated_cost':'NaN'},{'final_cost':'-1'},{'estimated_cost':'1.234'},{'state':'closed'},{'reported_on':str(T+timedelta(days=1))}]:
  with pytest.raises(ValueError):s.save(db,values,item.id,item.version)
  db.rollback()
 assert economics(db)==before

def test_provider_reused_without_bank_or_tax_changes(context):
 from backend.models.provider import Provider
 db,b=context;p=Provider(legal_name='Profesional sintético',tax_id='SINTETICO',iban='NO-REAL',active=False);db.add(p);db.commit();pid=p.id
 s.save_provider(db,{'legal_name':p.legal_name,'phone':'000000000','email':'demo@example.invalid','specialty':'Fontanería','notes':'Dato sintético'},pid);db.commit()
 item=issue(db,b,provider_id=pid)
 assert db.scalars(select(Provider)).all()==[p] and (p.tax_id,p.iban,p.active)==('SINTETICO','NO-REAL',False)
 assert item.provider.id==pid

def test_history_and_file_metadata_immutable(context):
 db,b=context;item=issue(db,b);f=files.upload(db,item.id,png(),'foto.png');db.commit()
 for query in ['UPDATE maintenance_events SET details=\'{}\'','DELETE FROM maintenance_events','DELETE FROM maintenance_issues','UPDATE maintenance_attachments SET filename=\'otro.png\'','DELETE FROM maintenance_attachments']:
  with pytest.raises(IntegrityError):db.execute(text(query))
  db.rollback()
 assert files.download(db,db.get(Attachment,f.id))

def test_attachments_normalization_tamper_and_rollback(context):
 db,b=context;item=issue(db,b)
 image=Image.new('RGB',(32,32),'red');out=io.BytesIO();exif=Image.Exif();exif[270]='private metadata';image.save(out,format='JPEG',exif=exif)
 row=files.upload(db,item.id,out.getvalue(),'imagen.jpg');db.commit()
 assert not Image.open(io.BytesIO(files.download(db,row))).getexif()
 path=files.file_path(db,row.id,row.format);path.write_bytes(b'tampered')
 with pytest.raises(ValueError,match='Integridad'):files.download(db,row)
 other=files.upload(db,item.id,png(),'segunda.png');pending=files.file_path(db,other.id,other.format);db.rollback();assert not pending.exists()
 with pytest.raises(ValueError):files.file_path(db,'../../private','png')

@pytest.mark.parametrize('name,raw',[('../x.png',b'x'),('x.svg',b'<svg/>'),('x.png',b'%PDF-1.7'),('x.pdf',b'notpdf'),('x.png',b'x'*10_000_001)],ids=['traversal','svg','fake-image','fake-pdf','oversize'])
def test_invalid_uploads(name,raw):
 with pytest.raises(ValueError):files.validate(raw,name)

def test_old_alert_settings_and_escalation(context):
 db,b=context;old=prefs.defaults();del old['maintenance'];p=prefs.path(db);raw=json.dumps(old);p.write_text(raw)
 assert prefs.load(db)['maintenance']['enabled'] and p.read_text()==raw
 item=issue(db,b,priority='low',reported_on=str(T-timedelta(days=31)))
 assert notices(db)[0].priority==0
 cfg=prefs.load(db);cfg['maintenance']['enabled']=False;prefs.save(db,cfg)
 assert not [a for a in alerts.calculate(db,prefs.load(db),T)[0] if a.type=='maintenance']

def test_http_forms_filters_attachment_and_csrf(context,client):
 db,b=context
 response=client.post('/maintenance/new',data={'title':'Incidencia HTTP','property_id':b.room.property_id})
 assert response.status_code==200 and 'Incidencia HTTP' in response.text
 item=db.scalar(select(Issue));assert item
 for url in ['/maintenance','/maintenance/new','/maintenance/issues/'+str(item.id)+'/edit','/maintenance/providers','/maintenance/providers/new','/maintenance?state=resolved','/maintenance?property_id='+str(b.room.property_id)+'&priority=normal&category=general']:
  r=client.get(url);assert r.status_code==200 and 'no-store' in r.headers['cache-control']
 assert 'Incidencia HTTP' not in client.get('/maintenance?state=resolved').text
 assert client.get('/maintenance?state=bad').status_code==400
 r=client.post(f'/maintenance/issues/{item.id}/attachments',files={'file':('demo.png',png(),'image/png')});assert r.status_code==200
 row=db.scalar(select(Attachment));r=client.get('/maintenance/files/'+row.id+'?inline=true');assert r.status_code==200 and 'no-store' in r.headers['cache-control'] and r.headers['content-disposition'].startswith('inline')
 assert client.get('/static/'+row.id+'.png').status_code==404
 assert client.get('/maintenance/files/not-valid').status_code==404
 from fastapi.testclient import TestClient
 with TestClient(client.app,base_url='http://127.0.0.1',client=('127.0.0.1',1)) as bare:
  bare.get('/maintenance');assert bare.post('/maintenance/new',data={'title':'CSRF','property_id':b.room.property_id}).status_code==403
 assert client.post(f'/maintenance/issues/{item.id}/attachments',content=b'x'*10_100_001,headers={'Content-Type':'application/octet-stream'}).status_code==413

def test_remote_read_only_and_public_exclusion(context):
 from fastapi import FastAPI
 from fastapi.staticfiles import StaticFiles
 from fastapi.testclient import TestClient
 from cryptography.hazmat.primitives.asymmetric import rsa
 from backend.core.admin_access import AccessConfig
 from backend.core.admin_security import AdminSecurityMiddleware
 from backend.api.routers.maintenance import router
 from backend.database.session import get_db
 from tests.integration.test_admin_remote_security import verifier,headers
 from backend.public.app_factory import create_public_app
 db,b=context;item=issue(db,b);row=files.upload(db,item.id,png(),'remota.png');db.commit();identifier=row.id
 key=rsa.generate_private_key(public_exponent=65537,key_size=2048);cfg=AccessConfig(True,'admin.example.test','https://test-team.cloudflareaccess.com','aud-test',('owner@example.test',))
 app=FastAPI();app.mount('/static',StaticFiles(directory='backend/static'),name='static');app.include_router(router);app.dependency_overrides[get_db]=lambda:db;app.add_middleware(AdminSecurityMiddleware,config=cfg,verifier=verifier(cfg,key))
 before=economics(db);db.execute(text('PRAGMA query_only=ON'))
 try:
  with TestClient(app,base_url='https://admin.example.test',client=('127.0.0.1',1),headers=headers(key)) as c:
   for url in ['/maintenance',f'/maintenance/issues/{item.id}','/maintenance/providers','/maintenance/files/'+identifier]:
    r=c.get(url);assert r.status_code==200 and 'no-store' in r.headers['cache-control']
   assert 'Guardar adjunto' not in c.get(f'/maintenance/issues/{item.id}').text
   for url in ['/maintenance/new',f'/maintenance/issues/{item.id}/edit','/maintenance/providers/new']:assert c.get(url).status_code==403
   for url in ['/maintenance/new',f'/maintenance/issues/{item.id}/state',f'/maintenance/issues/{item.id}/attachments',f'/maintenance/issues/{item.id}/notes','/maintenance/providers/new']:assert c.post(url,data={}).status_code==403
   assert c.get('/maintenance',headers={'Cf-Access-Jwt-Assertion':'bad'}).status_code==401
 finally:db.execute(text('PRAGMA query_only=OFF'))
 assert economics(db)==before
 assert not any(getattr(r,'path','').startswith('/maintenance') for r in create_public_app().routes)

def test_migration_additive_and_safe_downgrade(tmp_path):
 from sqlalchemy import create_engine
 from backend.database.base import Base
 from alembic.migration import MigrationContext
 from alembic.operations import Operations
 spec=importlib.util.spec_from_file_location('proposal','alembic/versions/b7e56f931012_maintenance.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
 assert m.down_revision=='a6d45e820901'
 engine=create_engine('sqlite:///'+str(tmp_path/'migration.sqlite'))
 with engine.begin() as conn:
  Base.metadata.create_all(conn,tables=[t for t in Base.metadata.sorted_tables if t not in TABLES])
  before=conn.exec_driver_sql("SELECT name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY name").all()
  with Operations.context(MigrationContext.configure(conn)):m.upgrade()
  after=conn.exec_driver_sql("SELECT name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' AND name NOT LIKE '%maintenance_%' ORDER BY name").all()
  assert before==after
  assert conn.exec_driver_sql('PRAGMA integrity_check').scalar()=='ok' and not conn.exec_driver_sql('PRAGMA foreign_key_check').all()
  with Operations.context(MigrationContext.configure(conn)):m.downgrade()
  assert before==conn.exec_driver_sql("SELECT name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY name").all()
 engine.dispose()


def test_existing_expense_link_survives_void_without_accounting(context,client):
 from backend.models.owner_settlement import Expense,ExpenseCategory
 db,b=context;category=ExpenseCategory(code='maintenance_demo',name='Categoría sintética');db.add(category);db.flush()
 e=Expense(request_key='77777777-7777-4777-8777-777777777777',fingerprint='a'*64,property_id=b.room.property_id,category_id=category.id,expense_date=T,concept='Gasto sintético existente',base_amount=10,vat_rate=0,vat_amount=0,withholding_rate=0,withholding_amount=0,total_amount=10,borne_by='owner',lifecycle='posted');db.add(e);db.commit();before=economics(db)
 item=issue(db,b,expense_id=e.id,final_cost='10');assert item.expense_id==e.id and economics(db)==before
 # External economic change is simulated in this disposable fixture only.
 from tests.unit.test_expense_corrections import act
 act(db,e);db.commit();before=economics(db)
 s.set_state(db,item.id,'resolved',item.version);db.commit();assert economics(db)==before and item.expense_id==e.id
 with pytest.raises(ValueError):s.save(db,{'title':'Otro','property_id':b.room.property_id,'expense_id':e.id})
 db.rollback();r=client.get(f'/maintenance/issues/{item.id}');assert r.status_code==200 and f'/expenses/{e.id}' in r.text

@pytest.mark.parametrize('kind',['pdf','docx'])
def test_valid_document_attachments(context,kind):
 db,b=context;item=issue(db,b);out=io.BytesIO()
 if kind=='pdf':
  from pypdf import PdfWriter
  w=PdfWriter();w.add_blank_page(width=200,height=200);w.write(out)
 else:
  out.write(Path('backend/document_templates/synthetic.docx').read_bytes())
 row=files.upload(db,item.id,out.getvalue(),'ejemplo.'+kind);db.commit()
 assert files.download(db,row)==out.getvalue() and row.format==kind


def test_populated_migration_refuses_data_loss(context):
 from alembic.migration import MigrationContext
 from alembic.operations import Operations
 db,b=context;item=issue(db,b)
 spec=importlib.util.spec_from_file_location('proposal','alembic/versions/b7e56f931012_maintenance.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
 with Operations.context(MigrationContext.configure(db.connection())):
  with pytest.raises(RuntimeError,match='history exists'):m.downgrade()
 assert db.get(Issue,item.id).title=='Grifo de prueba'


def test_chunked_upload_size_bounded_before_application():
 import asyncio
 from backend.core.maintenance_upload_limit import MaintenanceUploadLimit
 async def run():
  received=[];called=[]
  async def app(scope,receive,send):called.append(True)
  pieces=[{'type':'http.request','body':b'x'*5_100_000,'more_body':True},{'type':'http.request','body':b'x'*5_100_000,'more_body':False}]
  async def receive():return pieces.pop(0)
  async def send(value):received.append(value)
  await MaintenanceUploadLimit(app)({'type':'http','path':'/maintenance/issues/1/attachments','method':'POST','headers':[]},receive,send)
  assert received[0]['status']==413 and not called
 asyncio.run(run())

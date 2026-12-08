import json,importlib.util,asyncio
from pathlib import Path
from urllib.parse import urlparse,parse_qs,unquote
from datetime import timedelta
import pytest
from sqlalchemy import select,text,inspect
from sqlalchemy.exc import IntegrityError
from backend.models import Person,BookingParty
from backend.models.communication import CommunicationTemplate as Template,PreparedCommunication as Message,CommunicationReceipt as Receipt,TABLES,install_guards
from backend.services import communication_service as s
from backend.services.communication_catalog import initial_rows
from tests.alert_examples import booking,charge,pay,T

@pytest.fixture
def context(db_session,monkeypatch):
 monkeypatch.setattr(s,'business_today',lambda:T)
 from backend.services import alert_service
 monkeypatch.setattr(alert_service,'business_today',lambda:T)
 b=booking(db_session,name='Inquilina Uno Sintética');p=b.parties[0].person;p.email='uno@example.invalid';p.phone='+12025550101';db_session.add_all([Template(**r) for r in initial_rows()]);db_session.flush();install_guards(db_session.connection());db_session.commit();return db_session,b,p

def template(db,key='general',language='es'):return db.scalar(select(Template).where(Template.key==key,Template.language==language).order_by(Template.version.desc()))
def prepare(db,b,p,kind='general',language='es',**scope):
 sc=s.scope(db,{'booking_id':b.id,**scope});row=s.prepare(db,sc,[f'{p.id}:{b.id}'],template(db,kind,language).id,{'message.details':'Información sintética revisada.'})[0];db.commit();return row

def noncommunication(db):return {n:db.execute(text('SELECT * FROM "'+n+'"')).fetchall() for n in inspect(db.bind).get_table_names() if not n.startswith('communication_') and n!='prepared_communications'}

def test_catalog_versions_custom_and_literal_render(context):
 db,b,p=context;assert len(s.latest_templates(db))==16
 t=template(db);oldbody=t.body
 v={'expected_id':t.id,'title':'General revisado','category':'general','subject':'Información revisada','body':'Hola {{tenant.name}}','enabled':'on'}
 updated=s.save_template(db,v,t.id);db.commit();assert updated.version==2 and t.body==oldbody
 with pytest.raises(ValueError):s.save_template(db,v,t.id)
 db.rollback();custom=s.save_template(db,{'key':'custom_notice','language':'en','title':'Custom','category':'custom','subject':'Notice','body':'Hello {{tenant.name}}','enabled':'on'});db.commit();assert custom.version==1
 assert s.render('{{tenant.name}}',{'tenant.name':'<script>alert(1)</script>'})=='<script>alert(1)</script>'
 for value in ['{{__import__}}','{{tenant.name.__class__}}','{{x + 1}}']:
  with pytest.raises(ValueError):s.template_text(value,6000)


def test_collective_one_recipient_per_payload_and_no_economic_writes(context):
 db,b,p=context;p2=Person(full_name='Persona Dos Sintética',email='dos@example.invalid',phone='+12025550102');db.add(p2);db.flush();db.add(BookingParty(booking_id=b.id,person_id=p2.id,role='tenant'));db.commit();before=noncommunication(db)
 sc=s.scope(db,{'booking_id':b.id});rows=s.prepare(db,sc,[f'{p.id}:{b.id}',f'{p2.id}:{b.id}'],template(db).id,{'message.details':'Aviso común revisado.'});db.commit()
 assert len(rows)==2 and len({r.batch_id for r in rows})==1
 for row,other in [(rows[0],p2),(rows[1],p)]:
  links=s.channel_links(row);mail=links['email'];assert 'cc=' not in mail and other.email not in unquote(mail) and other.full_name not in unquote(mail)
  assert other.phone[1:] not in links['whatsapp']
 assert noncommunication(db)==before and not db.scalar(select(Receipt))


def test_sources_existing_balances_and_alert_resolution(context):
 db,b,p=context;c=charge(db,b,amount='125',due=T-timedelta(days=2));pay(db,b,c,'25');before=noncommunication(db)
 row=prepare(db,b,p,'payment',alert_id=f'unpaid_rent:{c.id}');snap=json.loads(row.snapshot)
 assert snap['values']['financial.rent_due']=='100.00' and 'FinancialService.charge_balance' in snap['sources']['financial.rent_due'];assert '100.00' in row.body
 assert noncommunication(db)==before
 pay(db,b,c,'100')
 with pytest.raises(ValueError,match='ya no está activa'):s.scope(db,{'alert_id':f'unpaid_rent:{c.id}'})


def test_absent_data_not_invented_and_manual_revision_history(context):
 db,b,p=context;row=prepare(db,b,p,'arrival');assert '[[FALTA: message.instructions]]' in row.body and s.channel_links(row)=={}
 newer=s.revise(db,row,row.subject,row.body.replace('[[FALTA: message.instructions]]','Instrucción ficticia revisada.'));db.commit()
 assert newer.parent_id==row.id and s.channel_links(newer) and json.loads(newer.snapshot)['edited']
 assert '[[FALTA:' in row.body and not db.scalar(select(Receipt))
 with pytest.raises(ValueError):s.revise(db,row,row.subject,'Otra versión concurrente')
 db.rollback()
 unpaid=prepare(db,b,p,'payment');assert '[[FALTA: financial.rent_due]]' in unpaid.body and s.channel_links(unpaid)=={}


def test_invalid_scope_duplicate_person_and_explicit_phone(context):
 db,b,p=context;other=booking(db,name='Otra Sintética')
 with pytest.raises(ValueError):s.scope(db,{'booking_id':b.id,'property_id':other.room.property_id})
 sc=s.scope(db,{'booking_id':b.id})
 with pytest.raises(ValueError):s.prepare(db,sc,[f'{other.parties[0].person_id}:{other.id}'],template(db).id,{})
 with pytest.raises(ValueError):s.prepare(db,sc,[f'{p.id}:{b.id}']*2,template(db).id,{})
 p.phone='612345678';p.email='first@example.invalid,second@example.invalid';db.commit();row=prepare(db,b,p);assert s.channel_links(row)=={}


def test_immutable_records_and_integrity(context):
 db,b,p=context;row=prepare(db,b,p)
 for sql in ['DELETE FROM prepared_communications','UPDATE prepared_communications SET body=\'changed\'','DELETE FROM communication_templates','UPDATE communication_templates SET body=\'changed\'']:
  with pytest.raises(IntegrityError):db.execute(text(sql))
  db.rollback()
 row.body='tampered'
 with pytest.raises(ValueError,match='Integridad'):s.channel_links(row)
 db.rollback()


def test_http_preparation_edit_template_and_no_send_endpoint(context,client):
 db,b,p=context;before=noncommunication(db)
 for path in ['/communications','/communications/templates','/communications/templates/new',f'/communications/compose?booking_id={b.id}']:
  r=client.get(path);assert r.status_code==200 and 'no-store' in r.headers['cache-control']
 response=client.post('/communications/prepare',data={'booking_id':b.id,'template_id':template(db).id,'recipient':f'{p.id}:{b.id}','message.details':'Texto revisado'});assert response.status_code==200
 row=db.scalar(select(Message));response=client.get('/communications/messages/'+row.id);assert 'Abrir WhatsApp' in response.text and 'envío no confirmado' in response.text
 r=client.post(f'/communications/messages/{row.id}/revise',data={'subject':'Asunto revisado','body':'Mensaje editado'});assert r.status_code==200 and 'Mensaje editado' in r.text
 assert client.post('/communications/send',data={}).status_code==404
 assert client.post(f'/communications/messages/{row.id}/sent',data={}).status_code==404
 assert noncommunication(db)==before and not db.scalar(select(Receipt))
 r=client.post('/communications/templates/new',data={'key':'from_ui','language':'en','title':'UI example','category':'custom','subject':'Example','body':'Hello {{tenant.name}}','enabled':'on'});assert r.status_code==200 and 'UI example' in r.text


def test_xss_and_channel_encoding(context,client):
 db,b,p=context;row=prepare(db,b,p)
 r=s.revise(db,row,'Revisión & prueba','<script>alert(1)</script> & texto\nSegunda línea');db.commit()
 response=client.get('/communications/messages/'+r.id);assert '<script>alert(1)</script>' not in response.text and '&lt;script&gt;' in response.text
 link=s.channel_links(r)['email'];assert parse_qs(urlparse(link).query)['body']==[r.body]
 with pytest.raises(ValueError):s.revise(db,r,'Asunto\nBcc: other@example.invalid','texto')


def test_remote_no_preparation_or_channels_and_csrf(context):
 from fastapi import FastAPI
 from fastapi.staticfiles import StaticFiles
 from fastapi.testclient import TestClient
 from cryptography.hazmat.primitives.asymmetric import rsa
 from backend.core.admin_access import AccessConfig
 from backend.core.admin_security import AdminSecurityMiddleware
 from backend.api.routers.communications import router
 from backend.database.session import get_db
 from tests.integration.test_admin_remote_security import verifier,headers
 from backend.app_factory import create_app
 from backend.public.app_factory import create_public_app
 db,b,p=context;row=prepare(db,b,p);key=rsa.generate_private_key(public_exponent=65537,key_size=2048);cfg=AccessConfig(True,'admin.example.test','https://test-team.cloudflareaccess.com','aud-test',('owner@example.test',))
 app=FastAPI();app.mount('/static',StaticFiles(directory='backend/static'),name='static');app.include_router(router);app.dependency_overrides[get_db]=lambda:db;app.add_middleware(AdminSecurityMiddleware,config=cfg,verifier=verifier(cfg,key))
 db.execute(text('PRAGMA query_only=ON'))
 try:
  with TestClient(app,base_url='https://admin.example.test',client=('127.0.0.1',1),headers=headers(key)) as c:
   for url in ['/communications','/communications/templates',f'/communications/templates/{template(db).id}','/communications/messages/'+row.id,'/communications/batches/'+row.batch_id]:
    r=c.get(url);assert r.status_code==200 and 'no-store' in r.headers['cache-control'];assert 'href="https://wa.me/' not in r.text and 'href="mailto:' not in r.text
   for url in ['/communications/compose','/communications/templates/new',f'/communications/templates/{template(db).id}/edit']:assert c.get(url).status_code==403
   for url in ['/communications/prepare','/communications/templates/new',f'/communications/messages/{row.id}/revise']:assert c.post(url,data={}).status_code==403
   assert c.get('/communications',headers={'Cf-Access-Jwt-Assertion':'bad'}).status_code==401
 finally:db.execute(text('PRAGMA query_only=OFF'))
 local=create_app(initialize_database=False);local.dependency_overrides[get_db]=lambda:db
 with TestClient(local,base_url='http://127.0.0.1',client=('127.0.0.1',1)) as c:
  c.get('/communications');assert c.post('/communications/prepare',data={}).status_code==403
 assert not any(getattr(r,'path','').startswith('/communications') for r in create_public_app().routes)


def test_migration_additive_and_delivery_disabled(tmp_path):
 from sqlalchemy import create_engine
 from backend.database.base import Base
 from alembic.migration import MigrationContext
 from alembic.operations import Operations
 from backend.services.communication_delivery import transport,DeliveryRequest
 spec=importlib.util.spec_from_file_location('proposal','alembic/versions/c8f670a41223_communications.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);assert m.down_revision=='b7e56f931012'
 engine=create_engine('sqlite:///'+str(tmp_path/'migration.sqlite'))
 with engine.begin() as conn:
  Base.metadata.create_all(conn,tables=[t for t in Base.metadata.sorted_tables if t not in TABLES])
  before=conn.exec_driver_sql("SELECT name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY name").all()
  with Operations.context(MigrationContext.configure(conn)):m.upgrade()
  names={r[0] for r in before};after=[r for r in conn.exec_driver_sql("SELECT name,sql FROM sqlite_master ORDER BY name").all() if r[0] in names];assert before==after
  assert conn.exec_driver_sql('SELECT count(*) FROM communication_templates').scalar()==16
  assert conn.exec_driver_sql('PRAGMA integrity_check').scalar()=='ok' and not conn.exec_driver_sql('PRAGMA foreign_key_check').all()
  with Operations.context(MigrationContext.configure(conn)):
   with pytest.raises(RuntimeError):m.downgrade()
 engine.dispose()
 with pytest.raises(RuntimeError,match='no está habilitado'):transport().dispatch(DeliveryRequest('synthetic','email','test-key'))

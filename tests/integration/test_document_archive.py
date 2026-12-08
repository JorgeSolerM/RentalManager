import io,json,asyncio
from pathlib import Path
import pytest
from sqlalchemy import select,text,inspect
from sqlalchemy.exc import IntegrityError
from pypdf import PdfWriter
from backend.models.document import DocumentVersion
from backend.models.document_archive import DocumentAttachment,install_archive_guards
from backend.database.document_schema_v1 import install_guards
from backend.services import document_archive as a, complementary_documents as s, document_service as library,document_pdf
from tests.d3_examples import seed_booking,seed_test_library
from backend.services.document_catalog import D6
@pytest.fixture
def booking(db_session):
 install_guards(db_session.connection());install_archive_guards(db_session.connection());db_session.commit();seed_test_library(db_session)
 for key in {k for slots in s.FAMILIES.values() for k,_ in slots if k.startswith('d4_')}:
  library.save_version(db_session,kind='clause',name=key,variant='v1',language='es',title='Test '+key,category='d4_review',payload={'blocks':[{'type':'paragraph','text':'Prueba para {{tenant.name}} sin valor jurídico.'}]})
 for category,slots in s.FAMILIES.items():
  if category in D6:continue
  library.save_version(db_session,kind='family',name='d4_'+category,variant='standard',language='es',title=category,category='d4_review',payload={'synthetic':True,'slots':[{'key':k,'required':v,'order':i,'default':'v1' if v else False} for i,(k,v) in enumerate(slots)]})
 db_session.commit();return seed_booking(db_session)
def pdf_bytes(active=False):
 w=PdfWriter();w.add_blank_page(400,600)
 if active:w.add_js('app.alert("test")')
 out=io.BytesIO();w.write(out);return out.getvalue()
@pytest.mark.parametrize('category',[k for k in s.FAMILIES if k not in D6])
def test_families_no_business_writes(db_session,booking,category):
 names=[n for n in inspect(db_session.bind).get_table_names() if not n.startswith('document_')]
 before={n:db_session.execute(text('SELECT * FROM "'+n+'"')).fetchall() for n in names}
 row=s.compose(db_session,booking.id,category,{'values':{'document.new_end':'2027-07-01'},'selection':{'c22':'v1'} if category=='annex' else ({'d4_property':'v1'} if category=='amendment' else {})});db_session.commit()
 assert library.download(db_session,row).startswith(b'PK')
 with pytest.raises(ValueError,match='deshabilitada'):library.issue(db_session,row)
 assert before=={n:db_session.execute(text('SELECT * FROM "'+n+'"')).fetchall() for n in names}
def test_optional_defaults_versions_approval(db_session,booking):
 library.save_defaults(db_session,'d4_termination','room',booking.room_id,{'selection':{'d4_return':'v1'}})
 first=s.compose(db_session,booking.id,'termination',{});db_session.commit()
 second=s.compose(db_session,booking.id,'termination',{'selection':{'d4_return':False}},parent_record_id=first.id);db_session.commit()
 assert any(c['key']=='d4_return' for c in json.loads(first.snapshot)['clauses'])
 assert not any(c['key']=='d4_return' for c in json.loads(second.snapshot)['clauses'])
 assert json.loads(second.snapshot)['parent_record_id']==first.id
 clause=db_session.scalar(select(DocumentVersion).where(DocumentVersion.key=='d4_return',DocumentVersion.kind=='clause'))
 with pytest.raises(ValueError):library.transition(db_session,clause,'approve')
 changed=library.save_version(db_session,kind='clause',name=clause.key,variant=clause.variant,language='es',title='Revisión',category='general',payload=json.loads(clause.payload));assert changed.category=='d4_review'
def test_signed_immutable_linked(db_session,booking):
 r=s.compose(db_session,booking.id,'termination',{});db_session.commit()
 args=dict(filename='firmado.pdf',title='Firmado sintético',category='termination',booking_id=booking.id,record_id=r.id,state='signed',signed_on='2027-04-15')
 with pytest.raises(ValueError):a.save(db_session,pdf_bytes(),**args)
 one=a.save(db_session,pdf_bytes(),**args,confirmed=True);db_session.commit()
 two=a.save(db_session,pdf_bytes(),**args,confirmed=True,parent_id=one.id);db_session.commit()
 assert two.id!=one.id and two.parent_id==one.id and two.record_id==r.id
 assert len(a.listing(db_session,tenant_id=one.tenant_id)[1])==2
 with pytest.raises(IntegrityError):db_session.execute(text("UPDATE document_attachments SET state='draft'"))
 db_session.rollback()
 with pytest.raises(IntegrityError):db_session.execute(text('DELETE FROM document_attachments'))
 db_session.rollback()
def test_types_paths_size_active_pdf(db_session,booking):
 for name,raw in [('../x.pdf',pdf_bytes()),('x.exe',b'MZ'),('x.pdf',b'PKfake'),('x.docx',b'PKfake'),('x.pdf',b'%PDF-'+b'0'*10_000_000),('x.pdf',pdf_bytes(True))]:
  with pytest.raises(ValueError):a.save(db_session,raw,filename=name,title='Test',category='contract',booking_id=booking.id)
 with pytest.raises(ValueError):a.file_path(db_session,'../../outside','pdf')
 assert not db_session.scalar(select(DocumentAttachment))
def test_pdf_failure_keeps_word(db_session,booking,monkeypatch):
 row=s.compose(db_session,booking.id,'termination',{});db_session.commit();original=library.download(db_session,row)
 monkeypatch.setenv('RM_DOCUMENT_SOFFICE',str(Path(db_session.bind.url.database).parent/'missing.exe'))
 with pytest.raises(ValueError,match='LibreOffice'):a.pdf(db_session,row.id)
 db_session.rollback();assert library.download(db_session,row)==original
 assert not db_session.scalar(select(DocumentAttachment))
def test_http_download_csrf_no_cache(client,db_session,booking):
 from fastapi.testclient import TestClient
 from backend.app_factory import create_app
 from backend.database.session import get_db
 r=client.get('/document-archive?booking_id='+str(booking.id));assert r.status_code==200 and 'no-store' in r.headers['cache-control']
 r=client.post('/document-archive/upload',data={'booking_id':str(booking.id),'title':'Contrato externo sintético','category':'contract','state':'issued'},files={'file':('original.pdf',pdf_bytes(),'application/pdf')});assert r.status_code==200
 row=db_session.scalar(select(DocumentAttachment));assert row
 download=client.get('/document-archive/files/'+row.id);assert download.content==pdf_bytes() and 'no-store' in download.headers['cache-control']
 app=create_app(initialize_database=False);app.dependency_overrides[get_db]=lambda:db_session
 raw=TestClient(app,base_url='http://127.0.0.1')
 assert raw.post('/document-archive/upload',data={}).status_code==403
 assert raw.post('/document-archive/upload',content=b'x'*10_100_001).status_code==413
 assert raw.get('/document-archive?booking_id=1',headers={'Host':'evil.example'}).status_code in (403,421)
 assert client.get('/document-archive/files/unknown').status_code==404
 assert client.get('/document-archive?tenant_id='+str(row.tenant_id)).status_code==200
 assert client.get('/document-archive/compose/1/extension').status_code==200

def test_chunked_upload_limit():
 from backend.core.document_upload_limit import DocumentUploadLimit
 called=[];sent=[];messages=[{'type':'http.request','body':b'x'*6_000_000,'more_body':True},{'type':'http.request','body':b'x'*6_000_000,'more_body':False}]
 async def app(*args):called.append(True)
 async def receive():return messages.pop(0)
 async def send(message):sent.append(message)
 asyncio.run(DocumentUploadLimit(app)({'type':'http','path':'/document-archive/upload'},receive,send))
 assert not called and sent[0]['status']==413

def test_archive_denied_with_valid_remote_jwt():
 from fastapi import FastAPI
 from fastapi.testclient import TestClient
 from cryptography.hazmat.primitives.asymmetric import rsa
 from backend.core.admin_access import AccessConfig
 from backend.core.admin_security import AdminSecurityMiddleware
 from backend.api.routers.document_archive import router
 from tests.integration.test_admin_remote_security import verifier,headers
 key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
 config=AccessConfig(True,'admin.example.test','https://test-team.cloudflareaccess.com','aud-test',('owner@example.test',))
 app=FastAPI();app.include_router(router);app.add_middleware(AdminSecurityMiddleware,config=config,verifier=verifier(config,key))
 with TestClient(app,base_url='https://admin.example.test',client=('127.0.0.1',1),headers=headers(key)) as client:
  for path in ['/document-archive?booking_id=1','/document-archive/files/example','/document-archive/compose/1/extension']:
   assert client.get(path).status_code==403
  for path in ['/document-archive/upload','/document-archive/records/example/pdf','/document-archive/compose/1/extension']:
   assert client.post(path).status_code==403

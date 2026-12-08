import json,io
import pytest
from sqlalchemy import select,text,inspect
from backend.models.document import DocumentVersion,DocumentRecord
from backend.models.document_archive import DocumentAttachment,install_archive_guards
from backend.database.document_schema_v1 import install_guards
from backend.services import complementary_documents as s,document_service as library,document_archive as archive
from backend.services.document_catalog import D6
from scripts.import_d6_structures import import_structures
from tests.d3_examples import seed_booking

@pytest.fixture
def booking(db_session):
 install_guards(db_session.connection());install_archive_guards(db_session.connection());db_session.commit()
 import_structures(db_session);db_session.commit();return seed_booking(db_session)

@pytest.mark.parametrize('category',list(D6))
def test_d6_structure_only_and_no_business_writes(db_session,booking,category):
 names=[n for n in inspect(db_session.bind).get_table_names() if not n.startswith('document_')]
 before={n:db_session.execute(text('SELECT * FROM "'+n+'"')).fetchall() for n in names}
 row=s.compose(db_session,booking.id,category,{});db_session.commit();snapshot=json.loads(row.snapshot)
 assert snapshot['d6_draft'] and snapshot['structure_only'] and row.status=='preview'
 if category in ('whole_home','commercial','garage','industrial','seasonal','rent_update_notice'):assert snapshot['amount_sources']['terms.rent']['reference'].startswith('BookingFinancialTerms:')
 assert library.download(db_session,row).startswith(b'PK')
 with pytest.raises(ValueError,match='deshabilitada'):library.issue(db_session,row)
 assert before=={n:db_session.execute(text('SELECT * FROM "'+n+'"')).fetchall() for n in names}

@pytest.mark.parametrize('name',['document.amount','document.updated_rent','document.deposit_return','document.deductions','terms.rent','terms.deposit'])
def test_amount_changes_need_identifiable_source(db_session,booking,name):
 category={'document.amount':'debt_acknowledgment','document.updated_rent':'rent_update_notice','document.deposit_return':'deposit_statement','document.deductions':'deposit_statement','terms.rent':'rent_update_notice','terms.deposit':'deposit_statement'}[name]
 with pytest.raises(ValueError,match='procedencia'):
  s.compose(db_session,booking.id,category,{'values':{name:'925.50'}})
 row=s.compose(db_session,booking.id,category,{'values':{name:'925.50'}},amount_sources={name:'Documento sintético REF-2027-01, revisión manual'})
 db_session.commit();data=json.loads(row.snapshot)['amount_sources'][name]
 assert data['reviewed']=='925.50' and data['reference'].startswith('Documento sintético')
 assert row.status=='preview'

def test_tenant_without_booking_archive_and_versions(db_session,booking):
 tenant=booking.parties[0].person_id
 first=s.compose(db_session,None,'incident_notice',{'values':{'document.details':'Incidencia sintética revisada.'}},parties={'tenant_id':tenant});db_session.commit()
 second=s.compose(db_session,None,'incident_notice',{},parties={'tenant_id':tenant},parent_record_id=first.id);db_session.commit()
 assert first.booking_id is None and json.loads(second.snapshot)['parent_record_id']==first.id
 assert {r.id for r in archive.listing(db_session,tenant_id=tenant)[0]}=={first.id,second.id}
 assert not json.loads(first.snapshot)['amount_sources']
 with pytest.raises(ValueError):s.compose(db_session,None,'incident_notice',{},parties={'tenant_id':999999})
 with pytest.raises(ValueError):s.compose(db_session,None,'incident_notice',{},parties={'tenant_id':tenant,'terms_id':1})

def test_d6_approval_and_unconfirmed_text_blocked(db_session,booking):
 clause=db_session.scalar(select(DocumentVersion).where(DocumentVersion.key=='d6_structure_whole_home'))
 with pytest.raises(ValueError):library.transition(db_session,clause,'approve')
 clone=library.save_version(db_session,kind='clause',name=clause.key,variant=clause.variant,language='es',title='Edición revisable',category='general',payload={'blocks':[{'type':'paragraph','text':'Texto de prueba'}]})
 assert clone.category=='d6_review' and json.loads(clone.payload)['provenance']['structure_only']
 # Provenance retention never enables real emission.
 with pytest.raises(ValueError):library.transition(db_session,clone,'approve')

def test_catalog_shared_forms_and_csrf(client,db_session,booking):
 for uri in ['/document-archive','/document-archive?booking_id=1','/document-archive?booking_id=1&tenant_id=','/document-archive?tenant_id=1','/document-archive?section=communications','/documents','/document-archive/compose/1/whole_home','/document-archive/compose/0/incident_notice?tenant_id=1']:
  response=client.get(uri);assert response.status_code==200,uri
  assert 'no-store' in response.headers['cache-control']
 response=client.post('/document-archive/compose/0/debt_acknowledgment',data={'reviewed':'on','tenant_id':'1','include.d6_structure_debt_acknowledgment':'on','variant.d6_structure_debt_acknowledgment':'structure','value.document.amount':'250.00','source.document.amount':'Extracto sintético DOC-DEMO'})
 assert response.status_code==200
 row=db_session.scalar(select(DocumentRecord));assert row and row.booking_id is None
 assert json.loads(row.snapshot)['amount_sources']['document.amount']['reference']=='Extracto sintético DOC-DEMO'
 assert client.get('/document-archive?section=unknown').status_code==404
 assert client.post('/document-archive/compose/1/unknown',data={'reviewed':'on'}).status_code==400
 assert client.get('/document-archive/compose/0/incident_notice').status_code==404

def test_new_generator_remote_denied():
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
  for uri in ['/document-archive','/document-archive/compose/0/incident_notice?tenant_id=1','/document-archive/compose/1/whole_home']:
   assert client.get(uri).status_code==403
   assert client.post(uri).status_code==403

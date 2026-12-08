import json
from datetime import date,timedelta,datetime
from pathlib import Path
import pytest
from sqlalchemy import select,event,text,inspect
from backend.services import alert_service as s,alert_settings as prefs
from backend.models.document import DocumentVersion,DocumentRecord
from backend.models.document_archive import DocumentAttachment
from backend.models.booking_financial_terms import BookingFinancialTerms
from tests.alert_examples import booking,charge,pay,T,F

def get(db,kind=None,today=T):
 rows,warnings=s.calculate(db,prefs.defaults(),today);assert not warnings
 assert len({r.id for r in rows})==len(rows)
 return [r for r in rows if not kind or r.type==kind]

@pytest.mark.parametrize('days,expected,priority',[(8,0,None),(7,1,1),(1,1,0),(0,1,0),(-1,0,None)])
def test_entry_window_single_event(db_session,days,expected,priority):
 b=booking(db_session,start=T+timedelta(days=days));rows=get(db_session,'arrival');assert len(rows)==expected
 if rows:assert rows[0].id==f'arrival:{b.id}' and rows[0].priority==priority

def test_exit_extension_and_cancellation(db_session):
 b=booking(db_session,end=T+timedelta(days=30));initial=get(db_session,'departure')[0];assert initial.priority==2
 for days,priority in [(15,1),(7,0)]:
  b.check_out=T+timedelta(days=days);db_session.commit();row=get(db_session,'departure')[0];assert row.id==initial.id and row.priority==priority and row.date==b.check_out
 b.check_out=T+timedelta(days=90);db_session.commit();assert not get(db_session,'departure')
 db_session.delete(b);db_session.commit();assert not get(db_session)

def test_effective_dates_and_no_price_inference(db_session):
 b=booking(db_session);b.expected_arrival_date=T+timedelta(days=1);db_session.commit()
 rows=get(db_session);assert next(a for a in rows if a.type=='arrival').date==b.expected_arrival_date
 assert not any(a.type in ('unpaid_rent','deposit_collection','deposit_return','documentation','rent_review') for a in rows)

def test_rent_partial_full_and_no_draft_or_future(db_session):
 b=booking(db_session);c=charge(db_session,b);charge(db_session,b,due=T+timedelta(days=10));charge(db_session,b,posted=False)
 row=get(db_session,'unpaid_rent')[0];assert '600.00' in row.detail
 pay(db_session,b,c,'250');after=get(db_session,'unpaid_rent');assert len(after)==1 and after[0].id==row.id and '350.00' in after[0].detail
 pay(db_session,b,c,'350');assert not get(db_session,'unpaid_rent')

def test_deposit_collection_and_return_partial_full(db_session):
 from tests.integration.api.test_audit_remediation import execute
 from tests.alert_examples import operation_values as values
 b=booking(db_session,start=T-timedelta(days=100),end=T-timedelta(days=1));c=charge(db_session,b,'security_deposit','300');assert len(get(db_session,'deposit_collection'))==1
 allocation=pay(db_session,b,c,'300');assert not get(db_session,'deposit_collection');row=get(db_session,'deposit_return')[0];assert '300.00' in row.detail and not get(db_session,'departure')
 auth=execute(db_session,b,values('authorize_refund','300',allocation.id));execute(db_session,b,values('refund','100',allocation.id,auth.id),money_moved=True);db_session.expire_all()
 row2=get(db_session,'deposit_return')[0];assert row2.id==row.id and '200.00' in row2.detail
 assert not get(db_session,'deposit_collection')
 execute(db_session,b,values('refund','200',allocation.id,auth.id),money_moved=True);db_session.expire_all();assert not get(db_session,'deposit_return')

def test_deposit_retained_is_not_assumed_returnable(db_session):
 from tests.integration.api.test_audit_remediation import execute
 from tests.alert_examples import operation_values as values
 b=booking(db_session,start=T-timedelta(days=100),end=T-timedelta(days=1));c=charge(db_session,b,'security_deposit','300');a=pay(db_session,b,c,'300')
 hold=execute(db_session,b,values('retain','300',a.id));db_session.expire_all();assert not get(db_session,'deposit_return')
 execute(db_session,b,values('release_retention','100',a.id,hold.id));db_session.expire_all();assert '100.00' in get(db_session,'deposit_return')[0].detail

def test_document_chains_resolve_without_completion_flags(db_session):
 from backend.services import document_service as library
 from uuid import uuid4
 b=booking(db_session);tenant=b.parties[0].person_id
 family=library.save_version(db_session,kind='family',name='alert_demo',variant='standard',language='es',title='Sintética',category='d3_review',payload={'synthetic':True,'slots':[{'key':'demo','required':False,'order':0}]});db_session.commit()
 first=DocumentRecord(id=str(uuid4()),family_id=family.id,booking_id=b.id,snapshot=json.dumps({'d3_draft':True,'context':{'tenant_id':tenant}}),sha256='0'*64);db_session.add(first);db_session.commit()
 second=DocumentRecord(id=str(uuid4()),family_id=family.id,booking_id=b.id,snapshot=json.dumps({'d4_draft':True,'parent_record_id':first.id,'context':{'tenant_id':tenant}}),sha256='0'*64);db_session.add(second);db_session.commit()
 assert len(get(db_session,'documentation'))==1 and '1 documento' in get(db_session,'documentation')[0].detail
 db_session.add(DocumentAttachment(id=str(uuid4()),booking_id=b.id,tenant_id=tenant,record_id=second.id,title='Firmado ficticio',category='contract',state='signed',format='pdf',sha256='0'*64,details='{}',signed_on=T.isoformat()));db_session.commit();assert not get(db_session,'documentation')

def test_anniversary_is_information_not_rent_change(db_session):
 b=booking(db_session,start=date(2025,12,15),end=date(2027,12,30));t=BookingFinancialTerms(booking_id=b.id,version=1,effective_from=b.check_in,monthly_rent=600,deposit_agreed=300,currency='EUR',usual_due_day=5,status='confirmed',confirmed_at=datetime.now());db_session.add(t);db_session.commit()
 a=get(db_session,'rent_review')[0];assert a.date==date(2026,12,15) and a.priority==0 and '600' not in a.detail
 assert t.monthly_rent==600

def test_read_only_projection_and_configuration_isolated(db_session):
 b=booking(db_session);charge(db_session,b)
 before={n:db_session.execute(text('select * from "'+n+'"')).fetchall() for n in inspect(db_session.bind).get_table_names()}
 statements=[]
 def record(conn,cursor,statement,parameters,context,executemany):statements.append(statement)
 event.listen(db_session.bind,'before_cursor_execute',record)
 try:get(db_session)
 finally:event.remove(db_session.bind,'before_cursor_execute',record)
 assert all(stmt.lstrip().upper().startswith('SELECT') for stmt in statements)
 assert not prefs.path(db_session).exists()
 cfg=prefs.defaults();cfg['arrival']['enabled']=False;prefs.save(db_session,cfg);assert not [a for a in s.calculate(db_session,prefs.load(db_session),T)[0] if a.type=='arrival']
 assert before=={n:db_session.execute(text('select * from "'+n+'"')).fetchall() for n in before}

@pytest.mark.parametrize('days',[[],[-1],[366],[True],[1,1],['7']])
def test_invalid_configuration(days):
 cfg=prefs.defaults();cfg['arrival']['days']=days
 with pytest.raises(ValueError):prefs.validate(cfg)

def test_http_filters_local_settings_and_no_cache(client,db_session,monkeypatch):
 monkeypatch.setattr(s,'business_today',lambda:T);booking(db_session)
 for url in ['/alerts','/alerts?property_id=&kind=arrival&sort=date','/alerts?view=rows','/alerts/count']:
  r=client.get(url);assert r.status_code==200 and 'no-store' in r.headers['cache-control']
 assert client.get('/alerts?kind=made_up').status_code==400
 form={k+'.days':','.join(map(str,v[1])) for k,v in s.TYPES.items()}
 assert client.post('/alerts/settings',data=form).status_code==200
 assert client.get('/alerts/count').json()['count']==0
 assert client.post('/alerts/complete',data={}).status_code==404

def test_remote_read_allowed_writes_denied(db_session,monkeypatch):
 from fastapi import FastAPI
 from fastapi.testclient import TestClient
 from cryptography.hazmat.primitives.asymmetric import rsa
 from backend.core.admin_access import AccessConfig
 from backend.core.admin_security import AdminSecurityMiddleware
 from backend.api.routers.alerts import router
 from backend.database.session import get_db
 from tests.integration.test_admin_remote_security import verifier,headers
 monkeypatch.setattr(s,'business_today',lambda:T);booking(db_session)
 key=rsa.generate_private_key(public_exponent=65537,key_size=2048);cfg=AccessConfig(True,'admin.example.test','https://test-team.cloudflareaccess.com','aud-test',('owner@example.test',))
 app=FastAPI();app.include_router(router);app.dependency_overrides[get_db]=lambda:db_session;app.add_middleware(AdminSecurityMiddleware,config=cfg,verifier=verifier(cfg,key))
 with TestClient(app,base_url='https://admin.example.test',client=('127.0.0.1',1),headers=headers(key)) as c:
  db_session.execute(text('PRAGMA query_only=ON'))
  try:
   assert c.get('/alerts/count').status_code==200
   assert c.get('/alerts?view=rows').status_code==200
   assert c.get('/alerts/settings').status_code==403
   assert c.post('/alerts/settings',data={}).status_code==403
  finally:db_session.execute(text('PRAGMA query_only=OFF'))
 assert not prefs.path(db_session).exists()

def test_local_csrf_fail_closed_and_public_surface(db_session):
 from fastapi import FastAPI
 from fastapi.testclient import TestClient
 from backend.app_factory import create_app
 from backend.public.app_factory import create_public_app
 from backend.api.routers.alerts import router
 from backend.database.session import get_db
 app=create_app(initialize_database=False);app.dependency_overrides[get_db]=lambda:db_session
 with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',1)) as c:
  assert c.get('/alerts/settings').status_code==200
  assert c.post('/alerts/settings',data={}).status_code==403
 assert not prefs.path(db_session).exists()
 bare=FastAPI();bare.include_router(router)
 with TestClient(bare) as c:assert c.get('/alerts/count').status_code==403
 assert not any(getattr(r,'path','').startswith('/alerts') for r in create_public_app().routes)

def test_structure_only_is_not_a_missing_signature(db_session):
 from scripts.import_d6_structures import import_structures
 from backend.services import complementary_documents
 b=booking(db_session);import_structures(db_session);db_session.commit()
 complementary_documents.compose(db_session,b.id,'incident_notice',{});db_session.commit()
 assert not get(db_session,'documentation')

def test_anniversary_february_29_without_new_obligation(db_session):
 b=booking(db_session,start=date(2024,2,29),end=date(2027,3,1));t=BookingFinancialTerms(booking_id=b.id,version=1,effective_from=b.check_in,monthly_rent=600,deposit_agreed=300,currency='EUR',usual_due_day=5,status='confirmed',confirmed_at=datetime.now());db_session.add(t);db_session.commit()
 a=get(db_session,'rent_review',date(2025,2,27))[0];assert a.date==date(2025,2,28)
 assert not db_session.scalars(select(__import__('backend.models.booking_charge',fromlist=['BookingCharge']).BookingCharge)).all()

"""Complete local HTTP flows, remote denials and atomic deposit decisions."""
import re
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,func,event,text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from backend.models import Payment,PaymentAllocation,BookingCharge
from backend.models.booking_economic_operation import BookingEconomicOperation as Op
from backend.models.owner_settlement import Expense
from backend.services.booking_economic_service import BookingEconomicService
from backend.services.payment_correction_service import PaymentCorrectionService
from backend.services.manual_payment_service import ManualPaymentService
from backend.services.financial_service import FinancialService
from tests.integration.api.test_audit_remediation import deposit,execute,values
from tests.integration.api.test_payment_correction_http import live_http,fields
from tests.integration.api.test_owner_loss_compensations_security import secured_app,config,key
from tests.integration.test_admin_remote_security import headers
from tests.unit.test_expense_service import expense


def reviewed(client,bid,v):
    url=f'/bookings/{bid}/finance/operations'
    page=client.get(url+'/new?kind='+v['kind']);assert page.status_code==200
    payload=fields(page).hidden|v
    page=client.post(url+'/review',data=payload);assert page.status_code==200,page.text
    return url,fields(page).hidden


def test_real_http_deposit_authorization_then_real_refund(live_http,db_session,deposit):
    b,c,p,a=deposit
    url,payload=reviewed(live_http,b.id,values('authorize_refund','100',a.id))
    assert live_http.post(url+'/confirm',data=payload).status_code==400
    payload['confirmed']='yes'
    assert live_http.post(url+'/confirm',data=payload).status_code==303
    auth=db_session.scalar(select(Op).where(Op.kind=='authorize_refund'))
    assert db_session.scalar(select(func.count(Payment.id)))==1
    url,payload=reviewed(live_http,b.id,values('refund','100',a.id,auth.id))
    payload['confirmed']='yes'
    assert live_http.post(url+'/confirm',data=payload).status_code==400
    payload['money_moved']='yes'
    assert live_http.post(url+'/confirm',data=payload).status_code==303
    assert live_http.post(url+'/confirm',data=payload).status_code==303
    result=BookingEconomicService().deposits(db_session,b.id)['summary']
    assert result['held']==200 and result['pending_constitution']==0
    assert db_session.scalar(select(func.count(Payment.id)))==2
    assert live_http.get(f'/bookings/{b.id}/finance').status_code==200


def test_extra_charge_collected_by_existing_circuit(db_session,deposit):
    b,c,p,a=deposit
    extra=execute(db_session,b,values('extraordinary','65'))
    from datetime import date
    receipt=ManualPaymentService().register(db_session,b.id,amount='65',effective_date=date(2026,1,3),method='cash',allocations=[(extra.target_charge_id,'65')],request_key=str(uuid4()))
    assert receipt.amount==65
    assert BookingEconomicService().finance.charge_balance(db_session,extra.target_charge_id).outstanding_amount==0
    assert db_session.scalar(select(func.count(Payment.id)))==2


@pytest.mark.parametrize('same_key',[True,False])
def test_concurrent_refund_authorization_never_overspends(db_session,deposit,same_key):
    b,c,p,a=deposit;bid=b.id;v=values('authorize_refund','200',a.id);s=BookingEconomicService()
    review=s.preview(db_session,bid,v);keys=[str(uuid4()),str(uuid4())]
    if same_key:keys[1]=keys[0]
    engine=db_session.get_bind();db_session.rollback()
    def apply(k):
        with Session(engine) as db:
            try:return s.confirm(db,bid,v,request_key=k,expected=review['fingerprint'],confirmed=True).id
            except ValueError:return None
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(apply,keys))
    assert (results[0]==results[1]) if same_key else results.count(None)==1
    assert db_session.scalar(select(func.count(Op.id)))==1
    assert s.deposits(db_session,bid)['summary']['available']==100


def test_sql_application_cannot_leave_incomplete_decision(db_session,deposit):
    b,c,p,a=deposit;s=BookingEconomicService();extra=execute(db_session,b,values('extraordinary','80'))
    op=Op(booking_id=b.id,kind='apply',amount=80,effective_date=p.effective_date,reason='Prueba SQL',evidence='Documento sintético',source_allocation_id=a.id,target_charge_id=extra.target_charge_id,target_allocation_id=9999,request_key=str(uuid4()),fingerprint='1'*64,reviewed_state='2'*64,snapshot={'target_before':'0.00'})
    db_session.add(op);db_session.commit()
    target=db_session.get(PaymentAllocation,9999)
    assert target.amount==80 and target.payment_id==p.id
    assert s.deposits(db_session,b.id)['summary']['held']==220
    assert s.finance.charge_balance(db_session,extra.target_charge_id).outstanding_amount==0


def test_failing_refund_allocation_rolls_back_money_and_decision(db_session,deposit):
    b,c,p,a=deposit;auth=execute(db_session,b,values('authorize_refund','100',a.id))
    db_session.execute(text("CREATE TRIGGER synthetic_fail BEFORE INSERT ON payment_allocations WHEN NEW.payment_id != %d BEGIN SELECT RAISE(ABORT,'synthetic failure'); END"%p.id));db_session.commit()
    with pytest.raises(IntegrityError):execute(db_session,b,values('refund','100',a.id,auth.id),money_moved=True)
    assert db_session.scalar(select(func.count(Payment.id)))==1
    assert db_session.scalar(select(func.count(Op.id)))==1
    assert BookingEconomicService().deposits(db_session,b.id)['summary']['authorized']==100


def test_deposit_original_cannot_be_corrected_after_decision(db_session,deposit):
    b,c,p,a=deposit;execute(db_session,b,values('retain','80',a.id))
    with pytest.raises(ValueError,match='fianza'):PaymentCorrectionService().preview(db_session,b.id,p.id,kind='void',reason='Error')
    assert p.lifecycle=='posted'


def test_new_routes_csrf_and_remote_write_denied(secured_app,db_session,deposit,key):
    b,c,p,a=deposit;url=f'/bookings/{b.id}/finance/operations'
    with TestClient(secured_app,base_url='http://127.0.0.1',client=('127.0.0.1',123)) as client:
        assert client.get(url+'/new').status_code==200
        for action in ('review','confirm'):
            response=client.post(url+'/'+action,data=values('extraordinary','10')|{'_rm_csrf':'invalid'},headers={'Accept':'text/html'})
            assert response.status_code==403 and 'Volver al formulario' in response.text
    with TestClient(secured_app,base_url='https://admin.example.test',client=('127.0.0.1',123),headers=headers(key)) as client:
        page=client.get(f'/bookings/{b.id}/finance');assert page.status_code==200
        assert 'Modo consulta' in page.text and '/operations/new' not in page.text
        assert client.get(url+'/new').status_code==403
        for action in ('review','confirm'):
            assert client.post(url+'/'+action,data=values('extraordinary','10')).status_code==403
    assert db_session.scalar(select(func.count(Op.id)))==0


def test_expense_html_intention_retry(live_http,db_session,expense):
    page=live_http.get('/expenses/new');assert page.status_code==200
    payload=fields(page).hidden|dict(property_id=str(expense.property_id),category_id=str(expense.category_id),expense_date=str(expense.expense_date),concept='Factura sintética HTTP',base_amount='55',vat_rate='0',withholding_rate='0')
    assert payload['request_key']
    first=live_http.post('/expenses/new',data=payload)
    assert first.status_code==303,first.text
    second=live_http.post('/expenses/new',data=payload)
    assert second.status_code==303 and first.headers['location']==second.headers['location']
    rejected=live_http.post('/expenses/new',data=payload|{'base_amount':'56'})
    assert rejected.status_code==200 and 'otros datos' in rejected.text # Existing HTML validation contract.
    assert db_session.scalar(select(func.count(Expense.id)))==2


from tests.integration.api.test_sepa_collections import scenario,create,COLLECTION
from backend.models.sepa_collection import SepaDebit


def test_banked_deposit_return_requires_releasing_decisions(client,db_session,scenario):
    service,b,_,_,charges=scenario
    batch=create(db_session,scenario,ids=[charges[1].id])
    service.export(db_session,batch.id);service.present(db_session,batch.id)
    debit=db_session.scalar(select(SepaDebit))
    service.collect(db_session,batch.id,[debit.id],COLLECTION)
    source=db_session.scalar(select(PaymentAllocation).where(PaymentAllocation.payment_id==debit.payment_id))
    v=values('retain','100',source.id);v['effective_date']=str(COLLECTION)
    hold=execute(db_session,b,v)
    count=db_session.scalar(select(func.count(Payment.id)))
    with pytest.raises(ValueError,match='libere las retenciones'):
        service.return_debits(db_session,batch.id,[debit.id],COLLECTION,'Devolución sintética')
    assert db_session.scalar(select(func.count(Payment.id)))==count and debit.status=='collected'
    release=values('release_retention','100',source.id,hold.id);release['effective_date']=str(COLLECTION)
    execute(db_session,b,release)
    service.return_debits(db_session,batch.id,[debit.id],COLLECTION,'Devolución sintética')
    state=BookingEconomicService().deposits(db_session,b.id)['summary']
    assert state['constituted']==0 and state['pending_constitution']==400 and state['held']==0
    assert FinancialService().charge_balance(db_session,charges[1].id).outstanding_amount==400

"""Independent monetary oracles and HTTP/SQL regressions for A-01/A-02/M-01."""
from datetime import date
from decimal import Decimal as D
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
import pytest
from sqlalchemy import select,func,text
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from backend.models import Payment,PaymentAllocation,BookingCharge
from backend.models.booking_economic_operation import BookingEconomicOperation as Op
from backend.models.owner_settlement import Expense,ExpensePayment
from backend.services.booking_economic_service import BookingEconomicService
from backend.services.financial_service import FinancialService
from backend.services.expense_service import ExpenseService
from tests.integration.api.test_booking_finance_routes import make_finance_booking
from tests.unit.test_expense_service import expense
from tests.integration.api.test_payment_correction_http import fields

@pytest.fixture
def deposit(db_session):
    b=make_finance_booking(db_session);f=FinancialService()
    c=f.create_charge(db_session,b.id,'security_deposit','Fianza sintética',date(2026,1,1),'300').data
    assert f.post_charge(db_session,c.id).success
    p=f.create_payment(db_session,b.id,date(2026,1,1),'300','receipt','bank_transfer').data
    assert f.post_payment(db_session,p.id).success
    a=f.allocate(db_session,p.id,c.id,'300').data
    return b,c,p,a

def values(kind,amount='100',source=None,parent=None,target=None):
    return dict(kind=kind,amount=amount,source_allocation_id=source,parent_id=parent,target_charge_id=target,
        effective_date='2026-01-02',reason='Decisión sintética',evidence='Documento sintético A',concept='Suministro extraordinario')

def execute(db,b,v,**kwargs):
    s=BookingEconomicService();review=s.preview(db,b.id,v)
    return s.confirm(db,b.id,v,request_key=kwargs.pop('request_key',str(uuid4())),expected=review['fingerprint'],confirmed=True,**kwargs)

def test_partial_and_complete_refunds_do_not_reopen_deposit(db_session,deposit):
    b,c,p,a=deposit;s=BookingEconomicService();f=FinancialService()
    auth=execute(db_session,b,values('authorize_refund','300',a.id))
    assert db_session.scalar(select(func.count(Payment.id)))==1
    for n in ('100','200'):
        execute(db_session,b,values('refund',n,a.id,auth.id),money_moved=True)
        assert f.charge_balance(db_session,c.id).outstanding_amount==0
        assert f.booking_summary(db_session,b.id).unapplied_balance==0
    v=s.deposits(db_session,b.id)['summary']
    assert (v['constituted'],v['refunded'],v['held'],v['pending_constitution'])==(D(300),D(300),D(0),D(0))
    assert sum((x.amount if x.direction=='receipt' else -x.amount for x in db_session.scalars(select(Payment))),D(0))==0
    with pytest.raises(ValueError):execute(db_session,b,values('refund','.01',a.id,auth.id),money_moved=True)
    assert db_session.get(PaymentAllocation,a.id).amount==300

def test_partially_constituted_not_inflated_after_return(db_session):
    b=make_finance_booking(db_session);f=FinancialService()
    c=f.create_charge(db_session,b.id,'security_deposit','Fianza parcial',date(2026,1,1),'300').data
    assert f.post_charge(db_session,c.id).success
    p=f.create_payment(db_session,b.id,date(2026,1,1),'200','receipt','cash').data
    assert f.post_payment(db_session,p.id).success
    a=f.allocate(db_session,p.id,c.id,'200').data
    with pytest.raises(ValueError):execute(db_session,b,values('authorize_refund','201',a.id))
    auth=execute(db_session,b,values('authorize_refund','100',a.id))
    execute(db_session,b,values('refund','100',a.id,auth.id),money_moved=True)
    v=BookingEconomicService().deposits(db_session,b.id)['summary']
    assert (v['required'],v['constituted'],v['pending_constitution'],v['held'])==(D(300),D(200),D(100),D(100))
    assert f.charge_balance(db_session,c.id).outstanding_amount==100 # unchanged, never 200

def test_retention_application_and_cash_refund_have_no_duplicate_money(db_session,deposit):
    b,c,p,a=deposit;s=BookingEconomicService();f=FinancialService()
    extra=execute(db_session,b,values('extraordinary','80'))
    held=execute(db_session,b,values('retain','80',a.id))
    assert s.deposits(db_session,b.id)['summary']['pending_return']==220
    for _ in range(2):execute(db_session,b,values('apply','40',a.id,held.id,extra.target_charge_id))
    auth=execute(db_session,b,values('authorize_refund','220',a.id))
    execute(db_session,b,values('refund','220',a.id,auth.id),money_moved=True)
    v=s.deposits(db_session,b.id)['summary']
    assert (v['applied'],v['refunded'],v['retained'],v['held'],v['pending_return'])==(D(80),D(220),D(0),D(0),D(0))
    assert db_session.scalar(select(func.count(Payment.id)))==2 # one receipt, one real refund
    summary=f.booking_summary(db_session,b.id)
    assert (summary.received_total,summary.allocated_total,summary.outstanding_balance,summary.unapplied_balance)==(D(80),D(80),D(0),D(0))
    assert f.charge_balance(db_session,extra.target_charge_id).outstanding_amount==0
    assert db_session.get(PaymentAllocation,a.id).amount==300
    assert f.repository.allocation_total_for_payment(db_session,p.id)==300

def test_authorization_cancellation_release_and_idempotency(db_session,deposit):
    b,c,p,a=deposit;s=BookingEconomicService();v=values('authorize_refund','100',a.id);key=str(uuid4())
    auth=execute(db_session,b,v,request_key=key)
    assert s.confirm(db_session,b.id,v,request_key=key,expected='stale-after-success',confirmed=True).id==auth.id
    with pytest.raises(ValueError):s.confirm(db_session,b.id,values('authorize_refund','101',a.id),request_key=key,expected='',confirmed=True)
    with pytest.raises(ValueError):execute(db_session,b,values('refund','100',a.id,auth.id))
    execute(db_session,b,values('cancel_refund','100',a.id,auth.id))
    held=execute(db_session,b,values('retain','100',a.id))
    execute(db_session,b,values('release_retention','100',a.id,held.id))
    assert s.deposits(db_session,b.id)['summary']['available']==300
    assert db_session.scalar(select(func.count(Payment.id)))==1

def test_deposit_decisions_sql_immutable_and_overspend(db_session,deposit):
    b,c,p,a=deposit;op=execute(db_session,b,values('retain','300',a.id))
    for statement in [f'UPDATE booking_economic_operations SET amount=1 WHERE id={op.id}',f'DELETE FROM booking_economic_operations WHERE id={op.id}',f'UPDATE payments SET amount=999 WHERE id={p.id}',f'UPDATE booking_charges SET amount=999 WHERE id={c.id}',f'DELETE FROM payment_allocations WHERE id={a.id}']:
        with pytest.raises(IntegrityError):db_session.execute(text(statement));db_session.commit()
        db_session.rollback()
    with pytest.raises(ValueError):execute(db_session,b,values('apply','.01',a.id,target=c.id))
    with pytest.raises(ValueError):execute(db_session,b,values('authorize_refund','.01',a.id))

def test_expense_request_idempotency_and_independent_intentions(db_session,expense):
    s=ExpenseService();v=dict(property_id=expense.property_id,category_id=expense.category_id,expense_date=expense.expense_date,
        concept='Otra factura',base_amount='10',vat_rate='0',withholding_rate='0',request_key=str(uuid4()))
    first=s.create(db_session,**v)
    assert s.create(db_session,**{**v,'base_amount':'10.00'}).id==first.id
    with pytest.raises(ValueError):s.create(db_session,**{**v,'concept':'Distinta'})
    assert s.create(db_session,**{**v,'request_key':str(uuid4())}).id!=first.id
    with pytest.raises(IntegrityError):db_session.execute(text('UPDATE expenses SET total_amount=999 WHERE id=:id'),{'id':first.id});db_session.commit()
    db_session.rollback()
    assert db_session.scalar(select(func.count(ExpensePayment.id)))==0

def test_expense_concurrent_retries(db_session,expense):
    v=dict(property_id=expense.property_id,category_id=expense.category_id,expense_date=expense.expense_date,
        concept='Concurrente',base_amount='10',vat_rate='0',withholding_rate='0',request_key=str(uuid4()))
    engine=db_session.get_bind();db_session.rollback()
    def create(_):
        with Session(engine) as db:return ExpenseService().create(db,**v).id
    with ThreadPoolExecutor(max_workers=2) as pool:ids=list(pool.map(create,range(2)))
    assert ids[0]==ids[1]

def test_operation_full_rollback_before_commit(db_session,deposit,monkeypatch):
    b,c,p,a=deposit;s=BookingEconomicService();v=values('extraordinary','55');review=s.preview(db_session,b.id,v)
    count=db_session.scalar(select(func.count(BookingCharge.id)))
    def fail():
        db_session.flush()
        raise RuntimeError('Synthetic failure before commit')
    monkeypatch.setattr(db_session,'commit',fail)
    with pytest.raises(RuntimeError):s.confirm(db_session,b.id,v,request_key=str(uuid4()),expected=review['fingerprint'],confirmed=True)
    assert db_session.scalar(select(func.count(Op.id)))==0
    assert db_session.scalar(select(func.count(BookingCharge.id)))==count

def test_extraordinary_real_http_review_confirm_and_retry(client,db_session,deposit):
    b,c,p,a=deposit
    page=client.get(f'/bookings/{b.id}/finance/operations/new?kind=extraordinary');assert page.status_code==200
    form=fields(page).hidden;form.update(values('extraordinary','40'))
    reviewed=client.post(f'/bookings/{b.id}/finance/operations/review',data=form);assert reviewed.status_code==200
    confirm=fields(reviewed).hidden;confirm['confirmed']='yes'
    response=client.post(f'/bookings/{b.id}/finance/operations/confirm',data=confirm);assert response.status_code==200
    assert 'Operación registrada' in response.text
    assert client.post(f'/bookings/{b.id}/finance/operations/confirm',data=confirm).status_code==200
    assert db_session.scalar(select(func.count(Op.id)))==1
    assert db_session.scalar(select(func.count(Payment.id)))==1


from tests.unit.test_owner_settlement_service import sample as owner_sample, preview as owner_preview
from backend.services.owner_settlement_service import OwnerSettlementService

def test_deposit_applied_to_rent_has_one_cash_receipt_and_owner_obligation(db_session,owner_sample):
    # Existing EUR500 rent receipt; add EUR100 genuine deposit, then apply it
    # to a separate EUR100 September rent obligation. Owner share: 50%, fee20%.
    b=owner_sample['booking'];f=FinancialService()
    deposit=f.create_charge(db_session,b.id,'security_deposit','Otra fianza',date(2026,9,1),'100').data
    assert f.post_charge(db_session,deposit.id).success
    receipt=f.create_payment(db_session,b.id,date(2026,9,15),'100','receipt','cash').data
    assert f.post_payment(db_session,receipt.id).success
    source=f.allocate(db_session,receipt.id,deposit.id,'100').data
    target=f.create_charge(db_session,b.id,'rent','Obligación adicional',date(2026,9,1),'100',service_period_start=date(2026,9,1),service_period_end=date(2026,10,1)).data
    assert f.post_charge(db_session,target.id).success
    v=values('apply','100',source.id,target=target.id);v['effective_date']='2026-09-16'
    execute(db_session,b,v)
    for owner in ('a','b'):
        totals=owner_preview(db_session,owner_sample,owner)['totals']
        assert D(totals['income'])==D('300') and D(totals['fees'])==D('60') and D(totals['payout_due'])==D('240')
    assert f.booking_summary(db_session,b.id).received_total==600
    assert db_session.scalar(select(func.count(Payment.id)))==2

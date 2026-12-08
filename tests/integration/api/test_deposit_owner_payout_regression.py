"""A-02-R1: classify pending returns by the original settled allocation, not receipt."""
from datetime import date
from decimal import Decimal as D
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
import json

import pytest
from sqlalchemy import select, func, event
from sqlalchemy.orm import Session

from backend.models import Owner, PropertyOwnership, Payment, PaymentAllocation, BookingCharge
from backend.models.owner_bank_account import OwnerBankAccount
from backend.models.owner_settlement import ManagementFeeTerms, SettlementChargePolicy, ExpenseCategory, OwnerPayout
from backend.services.financial_service import FinancialService
from backend.services.booking_economic_service import BookingEconomicService
from backend.services.owner_settlement_service import OwnerSettlementService
from backend.services.owner_payout_balance_service import OwnerPayoutBalanceService
from backend.services.expense_service import ExpenseService
from tests.integration.api.test_audit_remediation import execute, values
from tests.integration.api.test_booking_finance_routes import make_finance_booking

F=FinancialService(); S=OwnerSettlementService(); B=OwnerPayoutBalanceService()

@pytest.fixture
def deposit(db_session):
    db=db_session;b=make_finance_booking(db)
    c=F.create_charge(db,b.id,'security_deposit','Synthetic deposit',date(2026,1,1),'300',service_period_start=date(2026,1,1),service_period_end=date(2026,2,1)).data
    assert F.post_charge(db,c.id).success
    p=F.create_payment(db,b.id,date(2026,1,1),'300','receipt','bank_transfer').data
    assert F.post_payment(db,p.id).success
    a=F.allocate(db,p.id,c.id,'300').data
    return b,c,p,a

def configure(db,b,p,*,owners=1,fee='0',liquidable=True,deposit_liquidable=False):
    result=[]
    for i in range(owners):
        o=Owner(legal_name=f'Synthetic owner {i}');db.add(o);db.flush()
        db.add(PropertyOwnership(property_id=b.room.property_id,owner_id=o.id,ownership_percentage=D(100)/owners,active=True,effective_from=date(2026,1,1)))
        db.add(ManagementFeeTerms(property_id=b.room.property_id,owner_id=o.id,effective_from=date(2026,1,1),percentage=D(fee),vat_rate=D(0),withholding_rate=D(0)))
        account=OwnerBankAccount(owner_id=o.id,account_holder_name='SYNTHETIC',iban='ES9121000418450200051332',active=True,receives_settlements=True)
        db.add(account);db.flush();result.append((o,account))
    db.add(SettlementChargePolicy(charge_type='extraordinary',liquidable_to_owner=liquidable,included_in_management_fee_base=liquidable))
    if deposit_liquidable:db.add(SettlementChargePolicy(charge_type='security_deposit',liquidable_to_owner=True,included_in_management_fee_base=False))
    db.commit();S.set_custody(db,p.id,actor='manager')
    return result

def apply_deposit(db,b,a,parts):
    if not parts:return None
    total=sum(map(D,parts));extra=execute(db,b,values('extraordinary',str(total)))
    hold=execute(db,b,values('retain',str(total),a.id))
    for amount in parts:execute(db,b,values('apply',amount,a.id,hold.id,extra.target_charge_id))
    return extra.target_charge_id

def return_deposit(db,b,a,parts):
    if not parts:return
    authorization=execute(db,b,values('authorize_refund',str(sum(map(D,parts))),a.id))
    for amount in parts:execute(db,b,values('refund',amount,a.id,authorization.id),money_moved=True)

def draft(db,b,o,start=date(2026,1,1),end=date(2026,2,1)):
    v=S.preview(db,o.id,start,end,[b.room.property_id]);assert not v['errors']
    return S.save_draft(db,owner_id=o.id,start=start,end=end,property_ids=[b.room.property_id],excluded=[],expected=v['fingerprint'],request_key=str(uuid4()))

def payout(db,s,account,amount,key=None):
    return S.payout(db,s.id,amount=str(amount),effective_date=date(2026,2,2),bank_account_id=account.id,method='bank_transfer',request_key=key or str(uuid4()),reference=f'SYN-{amount}')

@pytest.mark.parametrize('late_return',[False,True])
@pytest.mark.parametrize('owners,fee,expense,parts,returns,liquidable',[
    (1,'0','0',['100'],['200'],True),
    (1,'10','20',['40','60'],['100','100'],True),
    (2,'10','20',['40','60'],['200'],True),
    (2,'20','0',['150','150'],[],True),
    (1,'0','0',['100'],['100'],True),
    (1,'0','0',[],['300'],True),
    (2,'0','0',['100'],['200'],False),
])
def test_deposit_to_extraordinary_then_return_and_owner_payout(db_session,deposit,owners,fee,expense,parts,returns,liquidable,late_return):
    db=db_session;b,c,p,a=deposit
    people=configure(db,b,p,owners=owners,fee=fee,liquidable=liquidable)
    applied=sum(map(D,parts));returned=sum(map(D,returns));target=apply_deposit(db,b,a,parts)
    if D(expense):
        cat=ExpenseCategory(code='SYN',name='Synthetic',active=True);db.add(cat);db.commit()
        E=ExpenseService();item=E.create(db,property_id=b.room.property_id,category_id=cat.id,expense_date=date(2026,1,2),concept='Synthetic maintenance',base_amount=expense,vat_rate='0',withholding_rate='0',request_key=str(uuid4()))
        E.pay(db,item.id,effective_date=date(2026,1,2),amount=expense,paid_by='manager',request_key=str(uuid4()))
    if not late_return:return_deposit(db,b,a,returns)
    closed=[]
    for o,account in people:
        s=draft(db,b,o)
        with pytest.raises(ValueError,match='Cierre'):payout(db,s,account,'1')
        if not applied or not liquidable:
            with pytest.raises(ValueError,match='No hay movimientos'):S.close(db,s.id,s.fingerprint)
        else:
            S.close(db,s.id,s.fingerprint);closed.append((s,account,json.dumps(s.snapshot,sort_keys=True)))
    if late_return:return_deposit(db,b,a,returns)
    view=BookingEconomicService().deposits(db,b.id)['summary']
    assert view['held']==D(300)-applied-returned
    assert view['pending_return']==D(300)-applied-returned and view['refunded']==returned and view['applied']==applied
    assert F.charge_balance(db,c.id).outstanding_amount==0
    if target:assert F.charge_balance(db,target).outstanding_amount==0
    # Exactly one real incoming transfer; allocation never creates another receipt.
    assert db.scalar(select(func.count()).select_from(Payment).where(Payment.direction=='receipt'))==1
    assert sum(db.scalars(select(Payment.amount).where(Payment.direction=='refund')),D(0))==returned
    due=((applied*(1-D(fee)/100) if liquidable else D(0))-D(expense))/owners
    for s,account,snapshot in closed:
        assert B.pending_returns(db,s.owner_id)==[]
        assert B.summary(db,s)['remaining']==due
        assert B.summary(db,s)['available']==due
        with pytest.raises(ValueError):payout(db,s,account,due+D('.01'))
        if due:
            key=str(uuid4());first=payout(db,s,account,due/2,key)
            assert payout(db,s,account,due/2,key).id==first.id
            with pytest.raises(ValueError):payout(db,s,account,due/2+D('.01'),key)
            payout(db,s,account,due/2)
        assert B.summary(db,s)['remaining']==0
        db.refresh(s);assert json.dumps(s.snapshot,sort_keys=True)==snapshot

def test_legitimate_refund_of_a_settled_deposit_still_blocks(db_session,deposit):
    db=db_session;b,c,p,a=deposit
    (o,account),=configure(db,b,p,deposit_liquidable=True)
    s=draft(db,b,o);S.close(db,s.id,s.fingerprint)
    with pytest.raises(ValueError,match='consumida en una liquidación'):
        return_deposit(db,b,a,['100'])
    # Legacy bank-return records still need protection even for a deposit type.
    # Use the existing checked payment/assignment services; no SQL guard bypass.
    refund=F.create_payment(db,b.id,date(2026,1,3),'100','refund','bank_transfer',corrects_payment_id=p.id).data
    assert F.post_payment(db,refund.id).success
    assert F.allocate(db,refund.id,c.id,'100').success
    assert B.pending_returns(db,o.id)
    with pytest.raises(ValueError,match='devoluciones pendientes'):payout(db,s,account,'1')
    # A draft adjustment does not consume the return or authorize a payout.
    adjustment=draft(db,b,o,date(2026,2,1),date(2026,3,1))
    assert B.pending_returns(db,o.id)
    S.close(db,adjustment.id,adjustment.fingerprint)
    assert not B.pending_returns(db,o.id)
    assert B.summary(db,s)['remaining']==300 and B.summary(db,s)['available']==200
    with pytest.raises(ValueError,match='fondos netos'):payout(db,s,account,'201')
    payout(db,s,account,'200')

def test_rent_return_remains_blocked_after_policy_changes(db_session,deposit):
    db=db_session;b,c,p,a=deposit
    (o,account),=configure(db,b,p)
    rent=F.create_charge(db,b.id,'rent','Synthetic rent',date(2026,1,1),'200',service_period_start=date(2026,1,1),service_period_end=date(2026,2,1)).data;assert F.post_charge(db,rent.id).success
    pay=F.create_payment(db,b.id,date(2026,1,1),'200','receipt','bank_transfer').data;assert F.post_payment(db,pay.id).success
    assert F.allocate(db,pay.id,rent.id,'200').success;S.set_custody(db,pay.id,actor='manager')
    apply_deposit(db,b,a,['100']);return_deposit(db,b,a,['200'])
    s=draft(db,b,o);S.close(db,s.id,s.fingerprint)
    refund=F.create_payment(db,b.id,date(2026,1,3),'50','refund','bank_transfer',corrects_payment_id=pay.id).data
    assert F.post_payment(db,refund.id).success;allocation=F.allocate(db,refund.id,rent.id,'50').data
    # Frozen economic attribution, not today's policy, governs historical returns.
    db.add(SettlementChargePolicy(charge_type='rent',liquidable_to_owner=False,included_in_management_fee_base=False));db.commit()
    assert B.pending_returns(db,o.id)==[allocation.id]
    with pytest.raises(ValueError,match='devoluciones pendientes'):payout(db,s,account,'1')
    adjustment=draft(db,b,o,date(2026,2,1),date(2026,3,1));assert B.pending_returns(db,o.id)==[allocation.id]
    S.close(db,adjustment.id,adjustment.fingerprint)
    assert B.pending_returns(db,o.id)==[]
    assert B.summary(db,s)['available']==250
    with pytest.raises(ValueError,match='fondos netos'):payout(db,s,account,'251')
    payout(db,s,account,'250')

@pytest.mark.parametrize('same_key',[False,True])
def test_payout_after_deposit_return_concurrent_retry(db_session,deposit,same_key):
    db=db_session;b,c,p,a=deposit;(o,account),=configure(db,b,p)
    apply_deposit(db,b,a,['100']);return_deposit(db,b,a,['200'])
    s=draft(db,b,o);S.close(db,s.id,s.fingerprint);sid,aid=s.id,account.id
    engine=db.get_bind();db.rollback();key=str(uuid4())
    def run(k):
        with Session(engine) as session:
            try:return S.payout(session,sid,amount='80',effective_date=date(2026,2,2),bank_account_id=aid,method='bank_transfer',request_key=k,reference='SYN-CONCURRENT').id
            except ValueError:return None
    with ThreadPoolExecutor(max_workers=2) as pool:result=list(pool.map(run,[key,key if same_key else str(uuid4())]))
    assert result[0]==result[1] and result[0] is not None if same_key else result.count(None)==1
    db.expire_all();assert db.scalar(select(func.count()).select_from(OwnerPayout))==1
    assert B.summary(db,s)['remaining']==20

def test_payout_after_deposit_return_atomic_rollback(db_session,deposit):
    db=db_session;b,c,p,a=deposit;(o,account),=configure(db,b,p)
    apply_deposit(db,b,a,['100']);return_deposit(db,b,a,['200'])
    s=draft(db,b,o);S.close(db,s.id,s.fingerprint)
    def fail(*_):raise RuntimeError('Synthetic failure after insert')
    event.listen(OwnerPayout,'after_insert',fail)
    try:
        with pytest.raises(RuntimeError,match='Synthetic failure'):payout(db,s,account,'100')
    finally:event.remove(OwnerPayout,'after_insert',fail)
    assert db.scalar(select(func.count()).select_from(OwnerPayout))==0
    assert B.summary(db,s)['remaining']==100
    payout(db,s,account,'100')

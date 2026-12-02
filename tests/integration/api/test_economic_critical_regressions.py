"""Audit regressions: current recurring plan and conserved owner refund cents."""
from datetime import date
from decimal import Decimal as D
from uuid import uuid4
from types import SimpleNamespace
import pytest
from sqlalchemy import select
from backend.models import BookingCharge, PropertyOwnership
from backend.models.owner_settlement import ExpenseCategory
from backend.services.financial_service import FinancialService
from backend.services.expense_service import ExpenseService
from backend.services.owner_settlement_service import OwnerSettlementService
from backend.services.settlement_money import split_money
from tests.integration.api.test_booking_finance_routes import make_finance_booking
from tests.unit.test_owner_settlement_service import sample
from tests.integration.api.test_payment_correction_http import live_http, fields


def stale(db):
    b = make_finance_booking(db)
    b.check_in, b.check_out = date(2027,1,1), date(2027,3,1)
    db.commit()
    f = FinancialService()
    t = f.create_terms_draft(db,b.id,b.check_in,'600').data
    assert f.confirm_terms(db,t.id).success
    assert f.generate_booking_charges(db,b.id,t.id).success
    assert sum(x.amount for x in f.repository.list_charges(db,b.id)) == D('1200')
    b.check_out = date(2027,2,1)
    db.commit()
    return b,t,f


@pytest.mark.parametrize('route', ['post','generate','regenerate'])
def test_legacy_http_stale_1200_current_600(client,db_session,route):
    b,t,f=stale(db_session)
    response=client.post(f'/bookings/{b.id}/finance/{route}',data={'terms_id':t.id})
    assert response.status_code == 200
    db_session.expire_all()
    rows=f.repository.list_charges(db_session,b.id)
    assert sum((r.amount for r in rows if r.lifecycle=='posted'),D(0)) == 0
    if route=='regenerate':
        assert sum(r.amount for r in rows)==D('600')
        assert f.post_generated_drafts(db_session,b.id).success
    else:
        assert sum(r.amount for r in rows)==D('1200')
        assert 'no coinciden' in response.text


def test_single_charge_cannot_bypass_plan_and_posted_history_is_preserved(db_session):
    b,t,f=stale(db_session)
    rows=f.repository.list_charges(db_session,b.id)
    assert not f.post_charge(db_session,rows[0].id).success
    assert f.regenerate_draft_charges(db_session,b.id,t.id).success
    assert f.post_generated_drafts(db_session,b.id).success
    before=[(r.id,r.amount,r.lifecycle) for r in f.repository.list_charges(db_session,b.id)]
    b.check_out=date(2027,3,1); db_session.commit()
    # Extension can add a new valid month without rewriting the existing month.
    assert f.generate_booking_charges(db_session,b.id,t.id).success
    b.check_out=date(2027,1,16); db_session.commit()
    assert not f.regenerate_draft_charges(db_session,b.id,t.id).success
    assert [(r.id,r.amount,r.lifecycle) for r in f.repository.list_charges(db_session,b.id) if r.lifecycle=='posted']==before


@pytest.mark.parametrize('field,value',[('amount',D('599.99')),('currency','USD'),('concept','Changed'),('generation_key','')])
def test_same_key_tampering_cannot_be_posted(db_session,field,value):
    b,t,f=stale(db_session)
    assert f.regenerate_draft_charges(db_session,b.id,t.id).success
    row=f.repository.list_charges(db_session,b.id)[0]
    setattr(row,field,value);db_session.commit()
    assert not f.post_generated_drafts(db_session,b.id).success
    assert not f.post_charge(db_session,row.id).success
    assert db_session.get(BookingCharge,row.id).lifecycle=='draft'


def refund_case(db,sample):
    category=ExpenseCategory(code='cent-audit',name='Synthetic cents',active=True)
    db.add(category);db.commit()
    e=ExpenseService()
    exp=e.create(db,property_id=sample['property'].id,category_id=category.id,
        expense_date=date(2026,9,1),concept='101.01 / 3 x 33.67',base_amount='101.01',vat_rate='0',withholding_rate='0')
    original=e.pay(db,exp.id,effective_date=date(2026,9,2),amount='101.01',paid_by='manager',request_key=str(uuid4()))
    return e,exp,original


def test_exact_three_refunds_and_frozen_attribution(db_session,sample):
    e,exp,original=refund_case(db_session,sample)
    s=OwnerSettlementService()
    source=s._expense_distribution(db_session,original,[])
    frozen=[SimpleNamespace(source_key=f'expense:{original.id}',snapshot={'distribution':source})]
    expected=[('16.84','16.83'),('16.84','16.83'),('16.83','16.84')]
    totals={o:D(row['amount']) for o,row in source.items()}
    for n,pair in enumerate(expected):
        r=e.pay(db_session,exp.id,effective_date=date(2026,9,3+n),amount='33.67',paid_by='manager',request_key=str(uuid4()),corrects_id=original.id)
        result=s._expense_distribution(db_session,r,frozen)
        assert tuple(-D(result[o]['amount']) for o in sorted(source,key=int))==tuple(map(D,pair))
        assert sum(D(v['amount']) for v in result.values()) == -D('33.67')
        for o in totals: totals[o]+=D(result[o]['amount'])
        frozen.append(SimpleNamespace(source_key=f'expense:{r.id}',snapshot={'distribution':result}))
    assert set(totals.values())=={D(0)}
    for owner in ('a','b'):
        view=s.preview(db_session,sample[owner].id,date(2026,9,1),date(2026,10,1),[exp.property_id])
        assert not view['errors']
        assert D(view['totals']['expenses'])==0
        draft=s.save_draft(db_session,owner_id=sample[owner].id,start=date(2026,9,1),end=date(2026,10,1),property_ids=[exp.property_id],excluded=[],expected=view['fingerprint'],request_key=str(uuid4()))
        s.close(db_session,draft.id,draft.fingerprint)
        assert D(draft.snapshot['totals']['expenses'])==0


def test_invalid_frozen_distribution_rejected(db_session,sample):
    e,exp,original=refund_case(db_session,sample)
    s=OwnerSettlementService();source=s._expense_distribution(db_session,original,[])
    source[str(sample['a'].id)]['amount']='50.52'
    with pytest.raises(ValueError,match='incoherente'):
        s._expense_distribution(db_session,original,[SimpleNamespace(source_key=f'expense:{original.id}',snapshot={'distribution':source})])


def test_refund_cent_conservation_independent_integer_oracle():
    import random
    from backend.services.settlement_money import split_refund
    rng=random.Random(917)
    for _ in range(300):
        initial={i:rng.randrange(0,5000) for i in range(1,5)}
        remaining=initial.copy(); returned={i:0 for i in initial}
        while sum(remaining.values()):
            amount=rng.randrange(1,sum(remaining.values())+1)
            actual=split_refund(D(amount)/100,{i:D(v)/100 for i,v in remaining.items()})
            assert sum(actual.values())==D(amount)/100
            for i,v in actual.items():
                cents=int(v*100)
                assert 0<=cents<=remaining[i]
                returned[i]+=cents;remaining[i]-=cents
        assert returned==initial
    assert split_refund(D('0'),{1:D(0)})=={1:D(0)}
    with pytest.raises(ValueError):split_refund(D('.02'),{1:D('.01')})


@pytest.mark.parametrize('paid_by',['manager','owner'])
def test_refund_uses_original_ownership_and_insertion_order(db_session,sample,paid_by):
    e,exp,unused=refund_case(db_session,sample)
    # A second expense permits testing the payer without mutating any movement.
    exp2=e.create(db_session,property_id=exp.property_id,category_id=exp.category_id,
        expense_date=date(2026,9,1),concept='Frozen owners',base_amount='0.03',vat_rate='0',withholding_rate='0')
    payer=dict(paid_by=paid_by,paid_by_owner_id=sample['a'].id if paid_by=='owner' else None)
    original=e.pay(db_session,exp2.id,effective_date=date(2026,9,2),amount='0.03',request_key=str(uuid4()),**payer)
    s=OwnerSettlementService();source=s._expense_distribution(db_session,original,[])
    frozen=[SimpleNamespace(source_key=f'expense:{original.id}',snapshot={'distribution':source})]
    # Ownership changes after a snapshot cannot redistribute this original.
    relations=db_session.scalars(select(PropertyOwnership).where(PropertyOwnership.property_id==exp.property_id)).all()
    for rel in relations: rel.ownership_percentage=D('80') if rel.owner_id==sample['a'].id else D('20')
    db_session.commit()
    returned={o:D(0) for o in source}
    for day in (9,7,8):
        r=e.pay(db_session,exp2.id,effective_date=date(2026,9,day),amount='0.01',request_key=str(uuid4()),corrects_id=original.id,**payer)
        row=s._expense_distribution(db_session,r,frozen)
        for o in source:
            assert row[o]['percentage']==source[o]['percentage']
            assert row[o]['manager']==(row[o]['amount'] if paid_by=='manager' else '0.00')
            returned[o]-=D(row[o]['amount'])
        frozen.append(SimpleNamespace(source_key=f'expense:{r.id}',snapshot={'distribution':row}))
    assert returned=={o:D(row['amount']) for o,row in source.items()}


def test_generated_post_rollback_and_concurrent_retry(db_session,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from sqlalchemy.orm import Session
    b,t,f=stale(db_session)
    assert f.regenerate_draft_charges(db_session,b.id,t.id).success
    bid=b.id
    original_flush=db_session.flush
    def fail(*args,**kwargs):
        if any(isinstance(x,BookingCharge) and x.lifecycle=='posted' for x in db_session.dirty):
            raise RuntimeError('synthetic flush failure')
        return original_flush(*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(db_session,'flush',fail)
        with pytest.raises(RuntimeError,match='synthetic'):
            f.post_generated_drafts(db_session,bid)
    assert all(x.lifecycle=='draft' for x in f.repository.list_charges(db_session,bid))
    engine=db_session.get_bind();db_session.rollback()
    def post(_):
        with Session(engine,autoflush=False) as db:
            return FinancialService().post_generated_drafts(db,bid).success
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(post,range(2)))==[False,True]
    rows=f.repository.list_charges(db_session,bid)
    assert sum(x.amount for x in rows if x.lifecycle=='posted')==D('600')



def test_inconsistent_historical_distribution_blocks_close(db_session,sample):
    from datetime import datetime
    from backend.models.owner_settlement import OwnerSettlement, OwnerSettlementLine
    e,exp,original=refund_case(db_session,sample)
    s=OwnerSettlementService()
    view=s.preview(db_session,sample['b'].id,date(2026,9,1),date(2026,10,1),[exp.property_id])
    target=s.save_draft(db_session,owner_id=sample['b'].id,start=date(2026,9,1),end=date(2026,10,1),property_ids=[exp.property_id],excluded=[],expected=view['fingerprint'],request_key=str(uuid4()))
    source=s._expense_distribution(db_session,original,[])
    source[str(sample['a'].id)]['amount']='50.52'
    # Synthetic malformed legacy snapshot: never update an existing historical row.
    legacy=OwnerSettlement(owner_id=sample['a'].id,period_start=date(2026,9,1),period_end=date(2026,10,1),status='draft',closed_at=datetime(2026,10,1),selection={},fingerprint='synthetic',snapshot={'totals':{'carry_forward':'0'}},request_key=str(uuid4()))
    db_session.add(legacy);db_session.flush()
    db_session.add(OwnerSettlementLine(settlement_id=legacy.id,owner_id=sample['a'].id,property_id=exp.property_id,kind='expense',source_key=f'expense:{original.id}',expense_payment_id=original.id,amount=D('50.52'),fee_amount=D(0),snapshot={'distribution':source}))
    db_session.commit()
    legacy.status='closed';db_session.commit() # Finish the legacy snapshot before it becomes immutable.
    assert s.preview(db_session,sample['b'].id,date(2026,9,1),date(2026,10,1),[exp.property_id])['errors']
    with pytest.raises(ValueError):s.close(db_session,target.id,target.fingerprint)
    db_session.refresh(target)
    assert target.status=='draft'



def test_existing_posted_1200_is_not_rewritten_to_600(db_session):
    b,t,f=stale(db_session)
    b.check_out=date(2027,3,1);db_session.commit()
    assert f.post_generated_drafts(db_session,b.id).success
    before=[(r.id,r.amount,r.posted_at,r.generation_key) for r in f.repository.list_charges(db_session,b.id)]
    b.check_out=date(2027,2,1);db_session.commit()
    assert not f.generate_booking_charges(db_session,b.id,t.id).success
    assert not f.regenerate_draft_charges(db_session,b.id,t.id).success
    assert not f.post_generated_drafts(db_session,b.id).success
    after=[(r.id,r.amount,r.posted_at,r.generation_key) for r in f.repository.list_charges(db_session,b.id)]
    assert before==after and sum(row[1] for row in after)==D('1200')
    assert f.generation_state(db_session,b,t)['posted_mismatch']



def test_real_http_three_expense_refunds(live_http,db_session,sample):
    e,exp,original=refund_case(db_session,sample)
    for n in range(3):
        page=live_http.get(f'/expenses/{exp.id}')
        assert page.status_code==200
        payload=fields(page).hidden|dict(effective_date=f'2026-09-0{3+n}',amount='33.67',paid_by='manager',method='bank_transfer',corrects_id=str(original.id))
        assert 'request_key' in payload
        response=live_http.post(f'/expenses/{exp.id}/payments',data=payload)
        assert response.status_code==303,response.text
        assert live_http.post(f'/expenses/{exp.id}/payments',data=payload).status_code==303
    assert e.balance(db_session,exp.id).paid==0
    assert len(e.payments(db_session,exp.id))==4
    for owner in ('a','b'):
        view=OwnerSettlementService().preview(db_session,sample[owner].id,date(2026,9,1),date(2026,10,1),[exp.property_id])
        assert not view['errors'] and D(view['totals']['expenses'])==0



def test_concurrent_partial_refunds_conserve_each_owner(db_session,sample):
    from concurrent.futures import ThreadPoolExecutor
    from sqlalchemy.orm import Session
    e,exp,original=refund_case(db_session,sample)
    eid,oid,pid=exp.id,original.id,exp.property_id
    owners=[sample[k].id for k in ('a','b')]
    engine=db_session.get_bind();db_session.rollback()
    def refund(_):
        with Session(engine,autoflush=False) as db:
            return ExpenseService().pay(db,eid,effective_date=date(2026,9,3),amount='33.67',paid_by='manager',request_key=str(uuid4()),corrects_id=oid).id
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert len(set(pool.map(refund,range(2))))==2
    e.pay(db_session,eid,effective_date=date(2026,9,4),amount='33.67',paid_by='manager',request_key=str(uuid4()),corrects_id=oid)
    assert e.balance(db_session,eid).paid==0
    for owner in owners:
        view=OwnerSettlementService().preview(db_session,owner,date(2026,9,1),date(2026,10,1),[pid])
        assert not view['errors'] and D(view['totals']['expenses'])==0

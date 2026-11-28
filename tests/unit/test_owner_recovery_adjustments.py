from uuid import uuid4
from decimal import Decimal
import pytest
from sqlalchemy import select, func
from backend.models.owner_recovery_adjustment import OwnerRecoveryAdjustment as Adjustment
from backend.models.owner_settlement import OwnerPayout
from backend.services.owner_recovery_adjustment_service import OwnerRecoveryAdjustmentService
from backend.services.owner_recovery_adjustment_state import adjustment_state, effective_limit
from tests.unit.test_owner_loss_compensations import (
    sample, paid, setup, confirm, application_values, authorization_values, owner_loss,
    balances, raw, register, recover, pay, compensations, extra, draft, service,
)

adjustments = OwnerRecoveryAdjustmentService()


def decision(s, r, loss=None, **changes):
    values = dict(recovery_id=r.id, owner_id=s.owner_id, loss_id=loss.id if loss else None,
        amount=str(r.amount), reason='Reparto explícito sintético', evidence='Acuerdo sintético y justificante',
        agreement_reviewed=True, reversals={})
    values.update(changes)
    return values


def apply_decision(db, i, values, key=None):
    preview = adjustments.preview(db, i.id, **values)
    return adjustments.confirm(db, i.id, **values, expected=preview['fingerprint'], request_key=key or str(uuid4()), confirmed=True)


def test_approved_example_and_real_payout(db_session, paid):
    s, p, bank = paid
    i, loss, auth = setup(db_session, s, p)
    app = confirm(db_session, i, application_values(s, auth))
    snapshots = [raw(x) for x in (s, p, loss, auth, app)]
    r1 = recover(db_session, i, bank, amount='20', bank_transaction_id='FIRST')
    apply_decision(db_session, i, decision(s, r1, loss))
    st = adjustment_state(db_session, i.id)
    assert st['residual'][loss.id] == 80 and effective_limit(auth,st) == 80
    assert balances.summary(db_session, s)['compensated'] == 40
    r2 = recover(db_session, i, bank, amount='50', bank_transaction_id='SECOND')
    with pytest.raises(ValueError, match='total requerido 10'):
        apply_decision(db_session, i, decision(s, r2, loss))
    before = balances.summary(db_session, s)
    op = apply_decision(db_session, i, decision(s, r2, loss, reversals={str(app.id): '10'}))
    after = balances.summary(db_session, s)
    assert after['compensated'] == 30 and after['remaining'] == before['remaining'] + 10
    assert after['cash_used'] == before['cash_used'] and after['deficit'] == before['deficit']
    assert not after['payout_blockers'] and op.after_state['reinstated'] == '10.00'
    assert snapshots == [raw(x) for x in (s, p, loss, auth, app)]
    assert db_session.scalar(select(func.count()).select_from(OwnerPayout)) == 1
    with pytest.raises(ValueError):
        confirm(db_session, i, application_values(s, auth, amount='0.01'))
    pay(db_session, s, bank, amount='10')
    assert balances.summary(db_session, s)['remaining'] == after['remaining'] - 10


@pytest.mark.parametrize('amount', ['20', '100'])
def test_unapplied_authorization_and_loss_history(db_session, paid, amount):
    s, p, bank = paid
    i, loss, auth = setup(db_session, s, p)
    r = recover(db_session, i, bank, amount=amount)
    before = balances.summary(db_session, s)
    apply_decision(db_session, i, decision(s, r, loss))
    st = adjustment_state(db_session, i.id)
    assert st['residual'][loss.id] == 100 - Decimal(amount)
    assert effective_limit(auth,st) == 100 - Decimal(amount)
    assert balances.summary(db_session, s)['remaining'] == before['remaining']
    with pytest.raises(ValueError):
        confirm(db_session, i, application_values(s, auth, amount=str(101-Decimal(amount))))


def test_partial_responsibility_not_global_loss(db_session, paid):
    s, p, bank = paid
    i = register(db_session, s, p)
    loss = owner_loss(db_session, s, i, amount='40')
    auth = confirm(db_session, i, authorization_values(s, loss))
    app = confirm(db_session, i, application_values(s, auth))
    r = recover(db_session, i, bank, amount='20')
    apply_decision(db_session, i, decision(s, r))  # Explicitly the unrecognized part.
    assert adjustment_state(db_session, i.id)['residual'][loss.id] == 40
    r = recover(db_session, i, bank, amount='70', bank_transaction_id='SECOND')
    with pytest.raises(ValueError):
        apply_decision(db_session, i, decision(s, r))
    apply_decision(db_session, i, decision(s, r, amount='40'))
    apply_decision(db_session, i, decision(s, r, loss, amount='30', reversals={str(app.id): '30'}))
    assert balances.summary(db_session, s)['compensated'] == 10


@pytest.mark.parametrize('responsible', ['manager', 'pending'])
def test_loss_without_compensation_and_later_assignment(db_session, paid, responsible):
    from tests.unit.test_owner_transfer_losses import recognize, losses, values
    s,p,bank=paid;i=register(db_session,s,p)
    loss=recognize(db_session,i,amount='100',responsible=responsible)
    r=recover(db_session,i,bank,amount='60')
    apply_decision(db_session,i,decision(s,r,loss))
    assert adjustment_state(db_session,i.id)['residual'][loss.id]==40
    assert balances.summary(db_session,s)['compensated']==0
    if responsible=='pending':
        v=values(kind='responsibility',loss_id=loss.id,amount='100',responsible='owner',responsible_owner_id=s.owner_id,agreement='Assigned',authorized=True)
        pr=losses.preview(db_session,i.id,**v)
        losses.confirm(db_session,i.id,**v,expected=pr['fingerprint'],request_key=str(uuid4()),confirmed=True)
        a=confirm(db_session,i,authorization_values(s,loss,amount='40'))
        confirm(db_session,i,application_values(s,a))
        assert balances.summary(db_session,s)['compensated']==40


def test_explicit_lower_agreement_limit_cannot_be_reused(db_session, paid):
    s,p,bank=paid;i,loss,a=setup(db_session,s,p)
    app=confirm(db_session,i,application_values(s,a))
    r=recover(db_session,i,bank,amount='20')
    apply_decision(db_session,i,decision(s,r,loss,authorization_limit='20',reversals={str(app.id):'20'}))
    assert adjustment_state(db_session,i.id)['residual'][loss.id]==80
    assert compensations.form(db_session,i.id)['limits'][a.id]==20
    with pytest.raises(ValueError):confirm(db_session,i,application_values(s,a,amount='1'))


def test_two_losses_and_partial_decisions_keep_hold(db_session, paid):
    s,p,bank=paid;i=register(db_session,s,p)
    l1=owner_loss(db_session,s,i,amount='40')
    l2=owner_loss(db_session,s,i,amount='60',evidence_reference='SECOND-LOSS')
    a1=confirm(db_session,i,authorization_values(s,l1));a2=confirm(db_session,i,authorization_values(s,l2))
    app1=confirm(db_session,i,application_values(s,a1));app2=confirm(db_session,i,application_values(s,a2,amount='60'))
    r=recover(db_session,i,bank,amount='100')
    apply_decision(db_session,i,decision(s,r,l1,amount='40',reversals={str(app1.id):'40'}))
    assert balances.summary(db_session,s)['payout_blockers']
    with pytest.raises(ValueError):pay(db_session,s,bank,amount='1')
    apply_decision(db_session,i,decision(s,r,l2,amount='60',reversals={str(app2.id):'60'}))
    b=balances.summary(db_session,s)
    assert b['compensated']==0 and not b['payout_blockers']
    assert adjustment_state(db_session,i.id)['residual']=={l1.id:0,l2.id:0}


def test_two_owners_decisions_do_not_cross_funds(db_session, paid, sample):
    s,p,bank=paid;other=draft(db_session,sample,'b');service.close(db_session,other.id,other.fingerprint)
    i=register(db_session,s,p,**extra(s,p,allocations={str(s.owner_id):'40',str(other.owner_id):'40'}))
    l1=owner_loss(db_session,s,i,amount='40');l2=owner_loss(db_session,other,i,amount='40',evidence_reference='OTHER')
    a1=confirm(db_session,i,authorization_values(s,l1));a2=confirm(db_session,i,authorization_values(other,l2))
    app1=confirm(db_session,i,application_values(s,a1));app2=confirm(db_session,i,application_values(other,a2))
    r=recover(db_session,i,bank,amount='60',allocations={str(s.owner_id):'30',str(other.owner_id):'30'})
    with pytest.raises(ValueError):apply_decision(db_session,i,decision(s,r,l2,amount='30',reversals={str(app2.id):'30'}))
    apply_decision(db_session,i,decision(s,r,l1,amount='30',reversals={str(app1.id):'30'}))
    assert not balances.summary(db_session,s)['payout_blockers']
    assert balances.summary(db_session,other)['payout_blockers']
    apply_decision(db_session,i,decision(other,r,l2,amount='30',reversals={str(app2.id):'30'}))
    assert balances.summary(db_session,s)['compensated']==balances.summary(db_session,other)['compensated']==10


def test_multiple_settlements_reversal_is_atomic(db_session, paid):
    from backend.models.owner_settlement import OwnerSettlement
    from datetime import date,datetime
    s,p,bank=paid;i,loss,a=setup(db_session,s,p)
    # Use a separate explicitly scoped agreement in a fresh incident.
    other=OwnerSettlement(owner_id=s.owner_id,period_start=date(2025,1,1),period_end=date(2025,2,1),status='closed',closed_at=datetime(2025,2,1),selection={},snapshot={'totals':{'payout_due':'100','funds_balance':'100','prior_balance':'0','carry_forward':'0'}},fingerprint='isolated',request_key=str(uuid4()))
    db_session.add(other);db_session.commit()
    i2=register(db_session,s,p,**extra(s,p,amount='100',allocations={str(s.owner_id):'100'}));l2=owner_loss(db_session,s,i2)
    a2=confirm(db_session,i2,authorization_values(s,l2,settlement_ids=[s.id,other.id]))
    app1=confirm(db_session,i2,application_values(s,a2,amount='40'));app2=confirm(db_session,i2,application_values(other,a2,amount='60'))
    r=recover(db_session,i2,bank,amount='70')
    b1=balances.summary(db_session,s)['remaining'];b2=balances.summary(db_session,other)['remaining']
    with pytest.raises(ValueError):apply_decision(db_session,i2,decision(s,r,l2,reversals={str(app1.id):'40',str(app2.id):'31'}))
    assert db_session.scalar(select(func.count()).select_from(Adjustment))==0
    apply_decision(db_session,i2,decision(s,r,l2,reversals={str(app1.id):'20',str(app2.id):'50'}))
    assert balances.summary(db_session,s)['remaining']==b1+20
    assert balances.summary(db_session,other)['remaining']==b2+50


def test_idempotency_stale_preview_and_rollback(db_session, paid, monkeypatch):
    import backend.services.owner_recovery_adjustment_service as module
    s,p,bank=paid;i,loss,a=setup(db_session,s,p);r=recover(db_session,i,bank,amount='20')
    v=decision(s,r,loss);preview=adjustments.preview(db_session,i.id,**v);key=str(uuid4())
    original=module.insert_adjustment
    def fail(*args,**kwargs):
        original(*args,**kwargs)
        raise RuntimeError('injected after flush')
    monkeypatch.setattr(module,'insert_adjustment',fail)
    with pytest.raises(RuntimeError):adjustments.confirm(db_session,i.id,**v,request_key=key,expected=preview['fingerprint'],confirmed=True)
    assert db_session.scalar(select(func.count()).select_from(Adjustment))==0
    monkeypatch.setattr(module,'insert_adjustment',original)
    recover(db_session,i,bank,amount='10',bank_transaction_id='NEW-RECEIPT')
    with pytest.raises(ValueError,match='desactualizada'):adjustments.confirm(db_session,i.id,**v,request_key=key,expected=preview['fingerprint'],confirmed=True)
    row=apply_decision(db_session,i,v,key)
    assert adjustments.confirm(db_session,i.id,**v,request_key=key,expected='old',confirmed=True).id==row.id
    with pytest.raises(ValueError,match='otra decisión'):adjustments.confirm(db_session,i.id,**(v|{'amount':'1'}),request_key=key,expected='old',confirmed=True)
    with pytest.raises(ValueError):apply_decision(db_session,i,v)


@pytest.mark.parametrize('same_key',[True,False])
def test_concurrent_decisions(db_session, paid, same_key):
    from concurrent.futures import ThreadPoolExecutor
    from sqlalchemy.orm import Session
    s,p,bank=paid;i,loss,a=setup(db_session,s,p);r=recover(db_session,i,bank,amount='20')
    v=decision(s,r,loss);pr=adjustments.preview(db_session,i.id,**v);key=str(uuid4());engine=db_session.get_bind();incident_id=i.id
    db_session.rollback()
    def run(n):
        with Session(engine) as db:
            try:return adjustments.confirm(db,incident_id,**v,request_key=key if same_key else str(uuid4()),expected=pr['fingerprint'],confirmed=True).id
            except ValueError:return None
    with ThreadPoolExecutor(max_workers=2) as pool:result=list(pool.map(run,range(2)))
    assert sum(x is not None for x in result)==(2 if same_key else 1)
    assert db_session.scalar(select(func.count()).select_from(Adjustment))==1


def test_accredited_payment_does_not_get_second_restitution(db_session, paid):
    s,p,bank=paid;i=register(db_session,s,p,kind='wrong_account',receipt_accredited=True,recipient_owner_id=s.owner_id)
    before=balances.summary(db_session,s)['remaining'];r=recover(db_session,i,bank,amount='20')
    assert balances.summary(db_session,s)['remaining']==before+20
    with pytest.raises(ValueError):apply_decision(db_session,i,decision(s,r))


def test_old_pdf_unchanged_new_pdf_shows_net_and_decision(db_session, paid, tmp_path):
    from backend.services.settlement_document_service import SettlementDocumentService
    from pypdf import PdfReader
    s,p,bank=paid;i,loss,a=setup(db_session,s,p);app=confirm(db_session,i,application_values(s,a))
    docs=SettlementDocumentService(tmp_path/'documents');old=docs.generate(db_session,s.id)
    _,path=docs.download(db_session,s.id,old['version']);original=path.read_bytes()
    r=recover(db_session,i,bank,amount='70');apply_decision(db_session,i,decision(s,r,loss,reversals={str(app.id):'10'}))
    new=docs.generate(db_session,s.id);_,newpath=docs.download(db_session,s.id,new['version'])
    assert new['version']>old['version'] and path.read_bytes()==original
    text=' '.join(page.extract_text() for page in PdfReader(newpath).pages)
    assert 'REGULARIZACIONES POSTERIORES' in text and 'reversión documentada' in text


@pytest.mark.parametrize('other',['recovery','payout'])
def test_concurrent_decision_and_real_cash(db_session,paid,other):
    from concurrent.futures import ThreadPoolExecutor
    from sqlalchemy.orm import Session
    from tests.unit.test_owner_transfer_recoveries import recoveries,reviewed,inputs,payinputs
    s,p,bank=paid;i,loss,a=setup(db_session,s,p)
    # Authorization alone has no owner-wide cash hold, so both previews exist.
    r=recover(db_session,i,bank,amount='20')
    v=decision(s,r,loss);pr=adjustments.preview(db_session,i.id,**v)
    target=i.id if other=='recovery' else s.id
    sv=recoveries if other=='recovery' else reviewed
    cv=inputs(bank,amount='10',bank_transaction_id='CONCURRENT') if other=='recovery' else payinputs(bank,amount='10')
    cp=sv.preview(db_session,target,**cv);engine=db_session.get_bind();iid=i.id;db_session.rollback()
    def run(which):
        with Session(engine) as db:
            try:
                if which:sv.confirm(db,target,**cv,request_key=str(uuid4()),expected=cp['fingerprint'],confirmed=True)
                else:adjustments.confirm(db,iid,**v,request_key=str(uuid4()),expected=pr['fingerprint'],confirmed=True)
                return True
            except ValueError:return False
    with ThreadPoolExecutor(max_workers=2) as pool:assert sum(pool.map(run,[False,True]))==1


def test_other_pending_attribution_hold_is_not_removed(db_session,paid):
    s,p,bank=paid;i,loss,a=setup(db_session,s,p);app=confirm(db_session,i,application_values(s,a))
    r=recover(db_session,i,bank,amount='70')
    register(db_session,s,p,**extra(s,p,allocations={},bank_transaction_id='UNATTRIBUTED'))
    apply_decision(db_session,i,decision(s,r,loss,reversals={str(app.id):'10'}))
    assert not any('Regularización posterior pendiente' in x for x in balances.summary(db_session,s)['payout_blockers'])
    assert balances.summary(db_session,s)['payout_blockers']
    with pytest.raises(ValueError):pay(db_session,s,bank,amount='1')


def test_recovery_before_loss_cannot_be_reallocated(db_session,paid):
    s,p,bank=paid;i=register(db_session,s,p)
    before=recover(db_session,i,bank,amount='20');loss=owner_loss(db_session,s,i,amount='80')
    with pytest.raises(ValueError):apply_decision(db_session,i,decision(s,before,loss))
    after=recover(db_session,i,bank,amount='10',bank_transaction_id='AFTER')
    apply_decision(db_session,i,decision(s,after,loss))
    assert adjustment_state(db_session,i.id)['residual'][loss.id]==70

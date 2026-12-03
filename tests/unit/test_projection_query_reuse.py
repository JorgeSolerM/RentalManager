"""Prevent redundant reads while retaining the existing economic projections."""
from decimal import Decimal
from sqlalchemy import event
from tests.unit.test_owner_transfer_losses import sample, paid, register, recognize
from backend.services.owner_transfer_state import incident_effects
from backend.services.financial_service import FinancialService
from backend.services.manual_payment_service import ManualPaymentService


def test_pending_computes_each_posted_charge_balance_once(db_session,sample,monkeypatch):
    service=ManualPaymentService();seen=[];original=service.finance.charge_balance
    def counted(db,charge_id):
        seen.append(charge_id);return original(db,charge_id)
    monkeypatch.setattr(service.finance,'charge_balance',counted)
    service.pending(db_session,sample['booking'].id)
    assert seen==[sample['charge'].id]


def test_loss_projection_reuses_recovery_and_regularization_reads(db_session,paid):
    settlement,payment,account=paid
    incident=register(db_session,settlement,payment)
    recognize(db_session,incident,amount='40')
    statements=[]
    def count(conn,cursor,sql,parameters,context,many):
        if sql.lstrip().upper().startswith('SELECT'):statements.append(sql)
    event.listen(db_session.bind,'before_cursor_execute',count)
    try: result=incident_effects(db_session,settlement.owner_id,settlement.id)
    finally:event.remove(db_session.bind,'before_cursor_execute',count)
    assert result['pending']==Decimal('100')
    assert result['losses'][0]['recognized']=='40.00'
    for table in ('owner_transfer_recoveries','owner_transfer_regularizations'):
        reads=[sql for sql in statements if 'FROM '+table in sql]
        assert len(reads)==1,(table,len(reads))

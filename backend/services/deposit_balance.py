"""One projection of non-cash deposit applications; original allocations stay intact."""
from decimal import Decimal
from sqlalchemy import select, func
from backend.models.booking_economic_operation import BookingEconomicOperation as Op
from backend.models.payment_allocation import PaymentAllocation
ZERO = Decimal('0.00')

def applied_from_payment(db, payment_id):
    return db.scalar(select(func.coalesce(func.sum(Op.amount),0)).join(PaymentAllocation, Op.source_allocation_id==PaymentAllocation.id).where(Op.kind=='apply',PaymentAllocation.payment_id==payment_id)) or ZERO

def deposit_effects(db, charge_id):
    rows=db.execute(select(Op.kind,func.sum(Op.amount)).join(PaymentAllocation,Op.source_allocation_id==PaymentAllocation.id).where(PaymentAllocation.charge_id==charge_id,Op.kind.in_(['refund','apply'])).group_by(Op.kind)).all()
    values=dict(rows)
    return values.get('refund',ZERO),values.get('apply',ZERO)

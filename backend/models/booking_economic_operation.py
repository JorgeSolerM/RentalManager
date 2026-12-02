"""Narrow, immutable decisions for manual charges and constituted deposits."""
from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, JSON, Numeric, String, Text, func, Index, text
from sqlalchemy.orm import Mapped, mapped_column
from backend.database.base import Base

class BookingEconomicOperation(Base):
    __tablename__ = 'booking_economic_operations'
    __table_args__ = (
        Index('uq_extraordinary_operation_charge','target_charge_id',unique=True,sqlite_where=text("kind='extraordinary'")),
        CheckConstraint("kind IN ('extraordinary','apply') OR target_charge_id IS NULL"),
        CheckConstraint("kind IN ('refund','cancel_refund','release_retention','apply') OR parent_id IS NULL"),
        CheckConstraint("kind IN ('extraordinary','authorize_refund','cancel_refund','refund','retain','release_retention','apply')"),
        CheckConstraint('amount > 0'),
        CheckConstraint('length(trim(reason)) > 0 AND length(trim(evidence)) > 0'),
        CheckConstraint("(kind='extraordinary' AND source_allocation_id IS NULL AND target_charge_id IS NOT NULL) OR (kind!='extraordinary' AND source_allocation_id IS NOT NULL)"),
        CheckConstraint("(kind IN ('refund','cancel_refund','release_retention') AND parent_id IS NOT NULL) OR kind NOT IN ('refund','cancel_refund','release_retention')"),
        CheckConstraint("(kind='refund' AND payment_id IS NOT NULL) OR (kind!='refund' AND payment_id IS NULL)"),
        CheckConstraint("(kind='apply' AND target_charge_id IS NOT NULL AND target_allocation_id IS NOT NULL) OR (kind!='apply' AND target_allocation_id IS NULL)"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey('bookings.id', ondelete='RESTRICT'), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    amount: Mapped[Decimal] = mapped_column(Numeric(12,2))
    effective_date: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str] = mapped_column(Text)
    source_allocation_id: Mapped[int | None] = mapped_column(ForeignKey('payment_allocations.id', ondelete='RESTRICT'), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey('booking_economic_operations.id', ondelete='RESTRICT'))
    target_charge_id: Mapped[int | None] = mapped_column(ForeignKey('booking_charges.id', ondelete='RESTRICT'))
    target_allocation_id: Mapped[int | None] = mapped_column(ForeignKey('payment_allocations.id', ondelete='RESTRICT', deferrable=True, initially='DEFERRED'))
    payment_id: Mapped[int | None] = mapped_column(ForeignKey('payments.id', ondelete='RESTRICT'), unique=True)
    request_key: Mapped[str] = mapped_column(String(36), unique=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    reviewed_state: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.current_timestamp())

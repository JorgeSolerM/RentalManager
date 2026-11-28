"""Immutable allocation of received money to loss decisions; never a cash entry."""
from decimal import Decimal
from sqlalchemy import CheckConstraint, ForeignKey, JSON, Numeric
from sqlalchemy.orm import Mapped, mapped_column
from backend.database.base import Base
from backend.models.owner_loss_compensation import AuditFields


class OwnerRecoveryAdjustment(AuditFields, Base):
    __tablename__ = 'owner_recovery_adjustments'
    __table_args__ = (
        CheckConstraint('amount > 0'),
        CheckConstraint('length(trim(reason))>0 AND length(trim(evidence))>0'),
        CheckConstraint('(loss_id IS NULL AND responsibility_id IS NULL AND authorization_id IS NULL) OR (loss_id IS NOT NULL AND responsibility_id IS NOT NULL)'),
        CheckConstraint('(authorization_id IS NULL AND authorization_limit IS NULL) OR (authorization_id IS NOT NULL AND authorization_limit IS NOT NULL AND authorization_limit >= 0)'),
        CheckConstraint("json_valid(reversals) AND json_type(reversals)='object'"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    recovery_id: Mapped[int] = mapped_column(ForeignKey('owner_transfer_recoveries.id', ondelete='RESTRICT'), index=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey('owners.id', ondelete='RESTRICT'), index=True)
    loss_id: Mapped[int | None] = mapped_column(ForeignKey('owner_transfer_regularizations.id', ondelete='RESTRICT'), index=True)
    responsibility_id: Mapped[int | None] = mapped_column(ForeignKey('owner_transfer_regularizations.id', ondelete='RESTRICT'))
    authorization_id: Mapped[int | None] = mapped_column(ForeignKey('owner_loss_compensation_authorizations.id', ondelete='RESTRICT'))
    authorization_limit: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    reversals: Mapped[dict] = mapped_column(JSON)

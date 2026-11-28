"""Queries for the recovery decision journal, without balance rules."""
from sqlalchemy import select
from backend.models.owner_recovery_adjustment import OwnerRecoveryAdjustment as Adjustment
from backend.models.owner_transfer_recovery import OwnerTransferRecovery


def adjustments_for_incident(db, incident_id):
    return list(db.scalars(select(Adjustment).join(OwnerTransferRecovery)
        .where(OwnerTransferRecovery.incident_id == incident_id).order_by(Adjustment.id)))


def adjustment_by_request(db, key):
    return db.scalar(select(Adjustment).where(Adjustment.request_key == key))


def insert_adjustment(db, **values):
    row = Adjustment(**values)
    db.add(row)
    db.flush()
    return row


def compensation_for_loss(db, loss_id):
    from backend.models.owner_loss_compensation import OwnerLossCompensationAuthorization as Authorization, OwnerLossCompensationApplication as Application
    auth = db.scalar(select(Authorization).where(Authorization.loss_id == loss_id)) if loss_id else None
    apps = list(db.scalars(select(Application).where(Application.authorization_id == auth.id).order_by(Application.id))) if auth else []
    return auth, apps

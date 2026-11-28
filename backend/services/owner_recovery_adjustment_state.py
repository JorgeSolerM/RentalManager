"""Single projection of reviewed recoveries, residual losses and net compensation."""
from decimal import Decimal
from sqlalchemy import select
from backend.models.owner_transfer_regularization import OwnerTransferRegularizationOperation as Loss
from backend.repositories.owner_recovery_adjustment_repository import adjustments_for_incident
from backend.services.owner_transfer_state import recovery_state
from backend.services.settlement_money import ZERO


def adjustment_state(db, incident_id, recovery_context=None, loss_operations=None):
    operations = loss_operations if loss_operations is not None else list(db.scalars(select(Loss).where(Loss.incident_id == incident_id).order_by(Loss.id)))
    losses = [x for x in operations if x.kind == 'recognize']
    assigned = {x.loss_id: x for x in operations if x.kind == 'responsibility'}
    responsibilities = {x.id: assigned.get(x.id, x) for x in losses}
    recoveries, allocations, audit = recovery_context if recovery_context is not None else recovery_state(db, incident_ids=[incident_id])
    recoveries = [r for r in recoveries if r.incident_id == incident_id]
    rows = adjustments_for_incident(db, incident_id)
    reduced = {x.id: ZERO for x in losses}
    reviewed = {r.id: ZERO for r in recoveries}
    reviewed_owner, reversed_amounts, limits = {}, {}, {}
    for row in rows:
        reviewed[row.recovery_id] += row.amount
        key = (row.recovery_id, row.owner_id)
        reviewed_owner[key] = reviewed_owner.get(key, ZERO) + row.amount
        if row.loss_id is not None:
            reduced[row.loss_id] += row.amount
        for key, amount in row.reversals.items():
            app_id = int(key)
            reversed_amounts[app_id] = reversed_amounts.get(app_id, ZERO) + Decimal(amount)
        if row.authorization_id is not None:
            limits[row.authorization_id] = min(limits.get(row.authorization_id, row.authorization_limit), row.authorization_limit)
    residual = {x.id: x.amount - reduced[x.id] for x in losses}
    cumulative, pending, later_ids, prior_owner = ZERO, {}, set(), {}
    first_received = Decimal(losses[0].before_state['recovered']) if losses else None
    for recovery in recoveries:
        cumulative += recovery.amount
        if first_received is not None and cumulative > first_received:
            later_ids.add(recovery.id)
            pending[recovery.id] = recovery.amount - reviewed[recovery.id]
        else:
            for owner, amount in allocations[recovery.id].items():
                prior_owner[int(owner)] = prior_owner.get(int(owner), ZERO) + Decimal(amount)
    return dict(losses=losses, responsibilities=responsibilities, recoveries=recoveries,
        allocations=allocations, recovery_audit=audit, rows=rows, reduced=reduced, residual=residual,
        reviewed=reviewed, reviewed_owner=reviewed_owner, reversed=reversed_amounts,
        pending=pending, later_ids=later_ids, prior_owner=prior_owner, limits=limits)


def net_application(application, state):
    return application.amount - state['reversed'].get(application.id, ZERO)


def raw(row):
    return {c.name: getattr(row, c.name) for c in row.__table__.columns}


def effective_limit(authorization, state):
    return min(authorization.amount, state['residual'][authorization.loss_id], state['limits'].get(authorization.id, authorization.amount))

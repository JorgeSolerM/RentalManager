"""Projection only: compensation never changes banking funds or frozen settlements."""
from decimal import Decimal
from sqlalchemy import select
from backend.models.owner_loss_compensation import OwnerLossCompensationAuthorization as Authorization, OwnerLossCompensationApplication as Application

ZERO = Decimal('0')


def compensation_state(db, owner_id, settlement_id, *, recovery_context=None, loss_operations=None):
    auth = list(db.scalars(select(Authorization).where(Authorization.owner_id == owner_id).order_by(Authorization.id)))
    apps = list(db.scalars(select(Application).where(Application.owner_id == owner_id).order_by(Application.id)))
    from backend.services.owner_recovery_adjustment_state import adjustment_state, net_application, raw
    from backend.services.owner_transfer_state import recovery_state
    if recovery_context is None:
        recovery_context = recovery_state(db, incident_ids={a.incident_id for a in auth})
    projections = {incident_id: adjustment_state(db, incident_id, recovery_context, None if loss_operations is None else [r for r in loss_operations if r.incident_id==incident_id]) for incident_id in {a.incident_id for a in auth}}
    current = [a for a in apps if a.settlement_id == settlement_id]
    blockers = []
    for a in auth:
        state = projections[a.incident_id]
        used = [x for x in apps if x.authorization_id == a.id]
        prior = set(a.after_state['recovery_ids'])
        for r in state['recoveries']:
            part = Decimal(state['allocations'][r.id].get(str(owner_id), '0'))
            pending = part - state['reviewed_owner'].get((r.id, owner_id), ZERO)
            if used and r.id not in prior and pending > ZERO:
                blockers.append(f'Acuerdo #{a.id}: Regularización posterior pendiente. Fondos del propietario bloqueados hasta revisar el reparto.')
                break
    auth_map = {a.id: a for a in auth}
    net = {a.id: net_application(a, projections[auth_map[a.authorization_id].incident_id]) for a in apps}
    adjustments = [r for state in projections.values() for r in state['rows'] if r.owner_id == owner_id]
    return dict(compensated=sum((net[x.id] for x in current), ZERO), applications=current,
                net=net, adjustments=adjustments, authorizations=auth, all_applications=apps, blockers=blockers,
                fingerprint_state=[*[raw(a) for a in auth], *[raw(a) for a in apps], *[raw(r) for r in adjustments]])


def document_compensations(db, settlement):
    state = compensation_state(db, settlement.owner_id, settlement.id)
    auth = {a.id: a for a in state['authorizations']}
    return [dict(id=a.id, settlement_id=a.settlement_id, incident_id=auth[a.authorization_id].incident_id,
                 loss_id=auth[a.authorization_id].loss_id, agreement=auth[a.authorization_id].agreement_reference,
                 amount=str(state['net'][a.id]), historical_amount=str(a.amount), reversed_amount=str(a.amount-state['net'][a.id]), date=str(a.created_at), informative=a.settlement_id != settlement.id)
            for a in state['all_applications'] if a.owner_id == settlement.owner_id and
            (a.settlement_id == settlement.id or a.created_at <= settlement.closed_at)]

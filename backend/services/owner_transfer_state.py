"""Read-only projection of immutable incidents and effective recovered funds."""
from decimal import Decimal
from sqlalchemy import select
from backend.models.owner_transfer_incident import OwnerTransferIncident, OwnerTransferOutflow, OwnerTransferIncidentOperation

def incident_state(db):
    incidents=list(db.scalars(select(OwnerTransferIncident).order_by(OwnerTransferIncident.id)))
    outflows={x.incident_id:x for x in db.scalars(select(OwnerTransferOutflow).order_by(OwnerTransferOutflow.id))}
    operations=list(db.scalars(select(OwnerTransferIncidentOperation).order_by(OwnerTransferIncidentOperation.created_at,OwnerTransferIncidentOperation.request_key)))
    current={}
    # An attribution supersedes register regardless of equal UTC timestamps.
    for kind in ('register','attribute'):
        for op in operations:
            if op.kind==kind:current[op.incident_id]=op.after_state
    return incidents,outflows,current,operations

def incident_effects(db, owner_id, settlement_id):
    incidents,outflows,states,operations=incident_state(db)
    recovery_rows, recovery_allocations, recovery_audit = recovery_state(db)
    from backend.services.owner_transfer_loss_state import loss_state
    from backend.models.owner_transfer_regularization import OwnerTransferRegularizationOperation
    regularizations=list(db.scalars(select(OwnerTransferRegularizationOperation).order_by(OwnerTransferRegularizationOperation.id)))
    losses=[dict(incident_id=i.id,**{k:v for k,v in loss_state(db,i,loss_operations=regularizations,recovery_context=(recovery_rows,recovery_allocations,recovery_audit)).items() if k!='operations'}) for i in incidents if i.intended_owner_id==owner_id or str(owner_id) in states.get(i.id,{}).get('allocations',{})]
    restored=Decimal('0'); credited_loss=Decimal('0')
    loss=Decimal('0');extra=Decimal('0');pending=Decimal('0');blockers=[];rows=[]
    for incident in incidents:
        state=states.get(incident.id,{})
        allocations=state.get('allocations',{})
        received=[r for r in recovery_rows if r.incident_id==incident.id]
        recovered=sum((r.amount for r in received),Decimal('0'))
        for recovery in received:
            parts=recovery_allocations[recovery.id]
            restored+=Decimal(parts.get(str(owner_id),'0'))
            if not parts:
                scope=list(map(int,allocations)) if allocations else state.get('scope',[])
                if not scope or owner_id in scope:blockers.append(f'Recuperación #{recovery.id}: ingreso recibido pendiente de atribución.')
        if incident.settlement_id==settlement_id and incident.receipt_accredited:credited_loss+=recovered
        if incident.source_kind=='extraordinary':
            extra+=Decimal(allocations.get(str(owner_id),'0'))
            if not allocations:
                scope=state.get('scope',[])
                if not scope or owner_id in scope:blockers.append(f'Incidencia #{incident.id}: fondos pendientes de atribución.')
        if incident.intended_owner_id==owner_id:
            pending+=Decimal('0') if incident.receipt_accredited else incident.affected_amount-recovered
        if incident.settlement_id==settlement_id:
            if incident.source_kind=='payout' and not incident.receipt_accredited:loss+=incident.affected_amount
            rows.append(dict(id=incident.id,kind=incident.kind,source_kind=incident.source_kind,payout_root_id=incident.payout_root_id,amount=str(incident.affected_amount),pending=str(Decimal('0') if incident.receipt_accredited else incident.affected_amount-recovered),recovered=str(recovered),review='Recepción acreditada' if incident.receipt_accredited else 'Requiere identificación' if incident.kind=='unknown_recipient' else 'Incidencia confirmada',funding='Atribuido' if allocations else 'Pendiente de atribución',allocations=allocations))
    from backend.services.owner_loss_compensation_state import compensation_state
    compensation=compensation_state(db,owner_id,settlement_id,recovery_context=(recovery_rows,recovery_allocations,recovery_audit),loss_operations=regularizations)
    blockers.extend(compensation['blockers'])
    raw=lambda x:{c.name:getattr(x,c.name) for c in x.__table__.columns}
    return dict(compensation=compensation,losses=losses,loss=loss,credited_loss=credited_loss,restored=restored,extra=extra,pending=pending,blockers=blockers,rows=rows,
        fingerprint_state=[losses,*compensation['fingerprint_state'],*[raw(x) for x in incidents],*[raw(x) for x in outflows.values()],*[raw(x) for x in operations],*[raw(x) for x in recovery_rows],*[raw(x) for x in recovery_audit],*[raw(x) for x in regularizations]])


def recovery_state(db, incident_ids=None):
    from backend.models.owner_transfer_recovery import OwnerTransferRecovery, OwnerRecoveryAttribution, OwnerRecoveryReturnLink
    query=select(OwnerTransferRecovery)
    if incident_ids is not None:query=query.where(OwnerTransferRecovery.incident_id.in_(incident_ids))
    recoveries=list(db.scalars(query.order_by(OwnerTransferRecovery.id)))
    if incident_ids is not None and not incident_ids:return recoveries,{},[]
    attribution_query=select(OwnerRecoveryAttribution)
    if incident_ids is not None:attribution_query=attribution_query.where(OwnerRecoveryAttribution.recovery_id.in_([r.id for r in recoveries]))
    audit=list(db.scalars(attribution_query.order_by(OwnerRecoveryAttribution.id)))
    parts={r.id:r.allocations for r in recoveries}
    for op in audit:parts[op.recovery_id]=op.allocations
    links_query=select(OwnerRecoveryReturnLink)
    if incident_ids is not None:links_query=links_query.where(OwnerRecoveryReturnLink.incident_id.in_(incident_ids))
    links=list(db.scalars(links_query.order_by(OwnerRecoveryReturnLink.id)))
    return recoveries,parts,[*audit,*links]

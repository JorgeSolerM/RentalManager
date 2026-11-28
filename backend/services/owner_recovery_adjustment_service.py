"""Explicit non-cash decisions after a real recovery. No automatic allocation or payout."""
from decimal import Decimal
from backend.repositories.owner_recovery_adjustment_repository import (
    adjustment_by_request, insert_adjustment, compensation_for_loss,
)
from backend.services.owner_recovery_adjustment_state import net_application, raw, effective_limit
from backend.services.owner_transfer_recovery_service import OwnerTransferRecoveryService
from backend.services.owner_loss_compensation_service import OwnerLossCompensationService
from backend.services.owner_transfer_incident_service import safe
from backend.services.expense_service import fingerprint, request_id
from backend.services.financial_transaction import financial_transaction
from backend.services.settlement_money import money, ZERO


class OwnerRecoveryAdjustmentService:
    def form(self, db, incident_id):
        return OwnerLossCompensationService().form(db, incident_id)

    def normalized(self, **inputs):
        try:
            values = {name: int(inputs[name]) for name in ('recovery_id', 'owner_id')}
            values['loss_id'] = int(inputs['loss_id']) if inputs.get('loss_id') not in ('', None, 'unrecognized') else None
            values['amount'] = str(money(inputs.get('amount')))
            values['authorization_limit'] = str(money(inputs['authorization_limit'])) if inputs.get('authorization_limit') not in ('', None) else None
            reversals = inputs.get('reversals') or {}
            values['reversals'] = {str(int(key)): str(money(value)) for key, value in reversals.items() if value not in ('', None) and money(value) != ZERO}
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ValueError('Seleccione recuperación, propietario e importes válidos.') from None
        if Decimal(values['amount']) <= ZERO or any(Decimal(v) <= ZERO for v in values['reversals'].values()):
            raise ValueError('Los importes deben ser positivos.')
        for name in ('reason', 'evidence'):
            value = safe(str(inputs.get(name) or '').strip())
            if not value or len(value) > 2000:
                raise ValueError('Motivo y evidencia explícitos obligatorios, hasta 2000 caracteres.')
            values[name] = value
        values['agreement_reviewed'] = inputs.get('agreement_reviewed') is True
        return values

    def preview(self, db, incident_id, **inputs):
        values = self.normalized(**inputs)
        view = self.form(db, incident_id)
        state, incident = view['adjustments'], view['incident']
        recovery = next((r for r in state['recoveries'] if r.id == values['recovery_id']), None)
        if not recovery or recovery.id not in state['later_ids'] or incident.receipt_accredited:
            raise ValueError('Seleccione una recuperación posterior a una pérdida no acreditada como pago.')
        owner, amount = values['owner_id'], Decimal(values['amount'])
        available = Decimal(state['allocations'][recovery.id].get(str(owner), '0')) - state['reviewed_owner'].get((recovery.id, owner), ZERO)
        if amount > available:
            raise ValueError('El importe supera la recuperación atribuida al propietario pendiente de revisar.')
        loss = next((l for l in state['losses'] if l.id == values['loss_id']), None)
        if values['loss_id'] and loss is None:
            raise ValueError('La pérdida no pertenece a esta incidencia.')
        responsible = state['responsibilities'].get(loss.id) if loss else None
        if loss:
            received_at_recovery = sum((r.amount for r in state['recoveries'] if r.id <= recovery.id), ZERO)
            if received_at_recovery <= Decimal(loss.before_state['recovered']):
                raise ValueError('Esta recuperación ya precedía al reconocimiento; no reduce otra vez la pérdida.')
            if amount > state['residual'][loss.id]:
                raise ValueError('La reducción supera la pérdida vigente.')
            if responsible.responsible == 'owner' and responsible.responsible_owner_id != owner:
                raise ValueError('La recuperación no corresponde al propietario responsable de esta pérdida.')
        residual = dict(state['residual'])
        if loss:
            residual[loss.id] -= amount
        accounted = sum((r.amount for r in state['recoveries']), ZERO) - sum(state['pending'].values(), ZERO)
        if sum(residual.values(), ZERO) > incident.affected_amount - accounted - amount:
            raise ValueError('El reparto dejaría pérdidas sin respaldo. Atribuya la recuperación a la pérdida correspondiente.')
        owner_accounted = state['prior_owner'].get(owner, ZERO) + sum((v for (rid, oid), v in state['reviewed_owner'].items() if oid == owner), ZERO)
        owner_residual = sum((residual[l.id] for l in state['losses'] if state['responsibilities'][l.id].responsible == 'owner' and state['responsibilities'][l.id].responsible_owner_id == owner), ZERO)
        if owner_residual > Decimal(view['state']['allocations'].get(str(owner), '0')) - owner_accounted - amount:
            raise ValueError('La responsabilidad residual supera los fondos no recuperados de este propietario.')
        auth, apps = compensation_for_loss(db, loss.id if loss else None)
        used = sum((net_application(a, state) for a in apps), ZERO)
        limit = None
        if auth:
            if not values['agreement_reviewed']:
                raise ValueError('Revise expresamente el acuerdo y justifique el límite retenido.')
            maximum = min(effective_limit(auth,state), residual[loss.id])
            limit = maximum if values['authorization_limit'] is None else Decimal(values['authorization_limit'])
            if limit < ZERO or limit > maximum:
                raise ValueError('El límite no puede aumentar ni superar la responsabilidad residual.')
        elif values['authorization_limit'] is not None or values['reversals']:
            raise ValueError('No existe autorización para estos ajustes.')
        reverse = sum((Decimal(v) for v in values['reversals'].values()), ZERO)
        required = max(ZERO, used - limit) if auth else ZERO
        if reverse > amount:
            raise ValueError('La restitución no puede superar la recuperación regularizada en esta decisión.')
        if reverse != required:
            raise ValueError(f'Indique explícitamente las aplicaciones a revertir: total requerido {required:.2f} €.')
        app_map = {str(a.id): a for a in apps}
        settlement_changes = {}
        for key, value in values['reversals'].items():
            app = app_map.get(key)
            if not app or Decimal(value) > net_application(app, state):
                raise ValueError('Aplicación ajena al acuerdo o reversión superior al importe neto.')
            settlement_changes[str(app.settlement_id)] = str(Decimal(settlement_changes.get(str(app.settlement_id), '0')) + Decimal(value))
        impact = dict(loss_before=str(sum(state['residual'].values(), ZERO)), loss_after=str(sum(residual.values(), ZERO)),
            responsibility_before=str(state['residual'][loss.id]) if loss else '0', responsibility_after=str(residual[loss.id]) if loss else '0',
            applied_before=str(used), applied_after=str(used - reverse), authorization_limit=str(limit) if limit is not None else None,
            reinstated=str(reverse), settlements=settlement_changes, cash_change='0.00',
            pending_after=str(sum(state['pending'].values(), ZERO) - amount))
        rv = OwnerTransferRecoveryService().form(db, incident_id)
        reviewed_state = [OwnerTransferRecoveryService().state(db, rv), [raw(x) for x in state['rows']],
            [raw(x) for x in state['losses']], [raw(x) for x in state['responsibilities'].values()],
            raw(auth) if auth else None, [raw(x) for x in apps], values, impact]
        return dict(**view, values=values, impact=impact, responsibility_id=responsible.id if responsible else None,
            authorization_id=auth.id if auth else None, fingerprint=fingerprint(reviewed_state))

    def confirm(self, db, incident_id, *, request_key, expected, confirmed=False, operator_id=None, **inputs):
        if confirmed is not True:
            raise ValueError('Confirme el reparto y su efecto sin movimiento bancario.')
        values = self.normalized(**inputs)
        key, digest = request_id(request_key), fingerprint([incident_id, values])
        with financial_transaction(db):
            old = adjustment_by_request(db, key)
            if old:
                if old.fingerprint != digest:
                    raise ValueError('Clave utilizada con otra decisión.')
                return old
            view = self.preview(db, incident_id, **values)
            if expected != view['fingerprint']:
                raise ValueError('La vista previa está desactualizada; vuelva a revisar.')
            impact = view['impact']
            return insert_adjustment(db, recovery_id=values['recovery_id'], owner_id=values['owner_id'],
                loss_id=values['loss_id'], responsibility_id=view['responsibility_id'], authorization_id=view['authorization_id'],
                authorization_limit=Decimal(impact['authorization_limit']) if impact['authorization_limit'] is not None else None,
                amount=Decimal(values['amount']), reversals=values['reversals'], reason=values['reason'], evidence=values['evidence'],
                operator_id=str(operator_id)[:160] if operator_id else None, before_state=dict(impact=impact, decision=values),
                after_state=impact, request_key=key, fingerprint=digest, reviewed_state=expected)

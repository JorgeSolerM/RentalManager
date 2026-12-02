"""Reviewed manual charges and deposit decisions. No bank execution."""
from datetime import date, timedelta
from decimal import Decimal
from sqlalchemy import select, func
from backend.core.business_time import business_today
from backend.models import Booking, BookingCharge, Payment, PaymentAllocation
from backend.models.booking_economic_operation import BookingEconomicOperation as Op
from backend.models.owner_settlement import OwnerSettlementLine, PaymentCustody
from backend.services.expense_service import fingerprint, request_id
from backend.services.financial_service import FinancialService
from backend.services.financial_transaction import financial_transaction
from backend.services.settlement_money import money, ZERO

KINDS = {'extraordinary':'Cargo extraordinario','authorize_refund':'Autorizar devolución',
    'cancel_refund':'Cancelar autorización pendiente','refund':'Registrar devolución efectuada',
    'retain':'Retener justificadamente','release_retention':'Liberar retención','apply':'Aplicar a un cargo pendiente'}

class BookingEconomicService:
    def __init__(self):
        self.finance=FinancialService()

    def history(self,db,booking_id):
        return list(db.scalars(select(Op).where(Op.booking_id==booking_id).order_by(Op.id)))

    def deposits(self,db,booking_id):
        charges=list(db.scalars(select(BookingCharge).where(BookingCharge.booking_id==booking_id,
            BookingCharge.type=='security_deposit',BookingCharge.lifecycle=='posted')))
        rows=[]; history=self.history(db,booking_id)
        for charge in charges:
            for allocation,payment in self.finance.repository.allocations_for_charge(db,charge.id):
                if payment.direction!='receipt' or payment.lifecycle!='posted': continue
                operations=[o for o in history if o.source_allocation_id==allocation.id]
                # Banking returns reduce constituted funds. Voluntary deposit refunds
                # remain a separate fact, not a newly collectible debt.
                returned=sum((a.amount for a,p in self.finance.repository.allocations_for_charge(db,charge.id)
                    if p.direction=='refund' and p.lifecycle=='posted' and p.corrects_payment_id==payment.id
                    and not any(o.payment_id==p.id for o in operations)),ZERO)
                constituted=money(allocation.amount-returned)
                totals={k:sum((o.amount for o in operations if o.kind==k),ZERO) for k in KINDS}
                authorized=totals['authorize_refund']-totals['refund']-totals['cancel_refund']
                retained=totals['retain']-totals['release_retention']-sum((o.amount for o in operations
                    if o.kind=='apply' and o.parent_id is not None),ZERO)
                held=constituted-totals['refund']-totals['apply']
                available=held-authorized-retained
                if min(available,retained,authorized,held)<ZERO: raise ValueError('La fianza presenta una incoherencia; requiere revisión.')
                custodies=list(db.scalars(select(PaymentCustody).where(PaymentCustody.payment_id==payment.id)))
                rows.append(dict(allocation=allocation,payment=payment,charge=charge,constituted=constituted,
                    refunded=totals['refund'],applied=totals['apply'],retained=retained,authorized=authorized,
                    held=held,available=available,custodies=custodies))
        constituted=sum((r['constituted'] for r in rows),ZERO)
        exigida=sum((c.amount for c in charges),ZERO)
        summary=dict(required=exigida,constituted=constituted,pending_constitution=max(ZERO,exigida-constituted))
        summary.update({key:sum((r[key] for r in rows),ZERO) for key in ['refunded','applied','retained','authorized','held','available']})
        summary['pending_return']=summary['held']-summary['retained']
        return dict(rows=rows,summary=summary,history=history)

    def normalize(self,values):
        kind=values.get('kind','')
        if kind not in KINDS: raise ValueError('Operación no válida.')
        amount=money(values.get('amount',''))
        if amount<=ZERO: raise ValueError('El importe debe ser positivo.')
        try: effective=date.fromisoformat(str(values.get('effective_date','')))
        except ValueError: raise ValueError('Fecha no válida.') from None
        reason=(values.get('reason') or '').strip();evidence=(values.get('evidence') or '').strip()
        if not reason or not evidence or max(len(reason),len(evidence))>1000:
            raise ValueError('Indique motivo y justificación de hasta 1000 caracteres.')
        concept=(values.get('concept') or '').strip()
        if kind=='extraordinary' and (not concept or len(concept)>255): raise ValueError('Indique un concepto de hasta 255 caracteres.')
        if kind!='extraordinary' and effective>business_today(): raise ValueError('La decisión o transferencia no puede ser futura.')
        try: ids={k:int(values[k]) if values.get(k) else None for k in ['source_allocation_id','parent_id','target_charge_id']}
        except (ValueError,TypeError): raise ValueError('Referencia no válida.') from None
        method=values.get('method') or 'bank_transfer'
        reference=(values.get('reference') or '').strip()
        if method not in ('bank_transfer','cash','other') or len(reference)>255: raise ValueError('Método o referencia no válidos.')
        return dict(kind=kind,amount=str(amount),effective_date=str(effective),reason=reason,evidence=evidence,
            concept=concept,method=method,reference=reference,**ids)

    def preview(self,db,booking_id,values):
        values=self.normalize(values); kind=values['kind']; amount=Decimal(values['amount'])
        booking=db.get(Booking,booking_id)
        if booking is None: raise ValueError('Reserva no encontrada.')
        view=self.deposits(db,booking_id); source=None;parent=None;target=None
        if kind!='extraordinary':
            source=next((r for r in view['rows'] if r['allocation'].id==values['source_allocation_id']),None)
            if source is None: raise ValueError('Seleccione un cobro de fianza constituida de esta reserva.')
            if len(source['custodies'])!=1 or source['custodies'][0].amount!=source['payment'].amount:
                raise ValueError('Identifique la custodia íntegra del cobro antes de operar.')
            if date.fromisoformat(values['effective_date'])<source['payment'].effective_date: raise ValueError('La fecha precede al cobro.')
            if db.scalar(select(OwnerSettlementLine.id).where(OwnerSettlementLine.payment_allocation_id==source['allocation'].id)):
                raise ValueError('Esta fianza fue consumida en una liquidación; requiere revisión independiente.')
            parent=next((o for o in view['history'] if o.id==values['parent_id']),None)
            if parent and (parent.source_allocation_id!=source['allocation'].id or date.fromisoformat(values['effective_date'])<parent.effective_date):
                raise ValueError('La decisión de origen no corresponde al cobro o fecha.')
            limit=source['available']
            if kind in ('refund','cancel_refund','release_retention') or (kind=='apply' and values['parent_id']):
                expected='authorize_refund' if kind in ('refund','cancel_refund') else 'retain'
                if not parent or parent.kind!=expected: raise ValueError('Seleccione la autorización o retención de origen.')
                consumed=sum((o.amount for o in view['history'] if o.parent_id==parent.id),ZERO)
                limit=parent.amount-consumed
            elif values['parent_id']: raise ValueError('Esta operación no admite una decisión de origen.')
            if amount>limit: raise ValueError('El importe supera la fianza constituida y disponible para esta operación.')
            if kind=='apply':
                target=db.get(BookingCharge,values['target_charge_id'])
                if (not target or target.booking_id!=booking_id or target.lifecycle!='posted' or target.direction!='debit'
                    or target.type in ('security_deposit','reservation_deposit','deposit_retention') or target.currency!='EUR'):
                    raise ValueError('Seleccione un cargo pendiente de esta reserva, distinto de la fianza.')
                from backend.services.payment_assignment_service import PaymentAssignmentService
                blocker=PaymentAssignmentService().charge_blocker(db,target)
                if blocker: raise ValueError(blocker)
                if amount>self.finance.charge_balance(db,target.id).outstanding_amount: raise ValueError('La aplicación supera el cargo pendiente.')
            elif values['target_charge_id']: raise ValueError('Esta operación no admite cargo de destino.')
        elif any(values[k] for k in ('source_allocation_id','parent_id','target_charge_id')):
            raise ValueError('Un cargo extraordinario no admite referencias de fianza.')
        state=dict(values=values,booking=booking_id,history=[(o.id,o.kind,str(o.amount)) for o in view['history']],
            balances={k:str(v) for k,v in view['summary'].items()},target=str(self.finance.charge_balance(db,target.id)) if target else None,
            source=[source['payment'].id,str(source['allocation'].amount),str(source['payment'].amount),
                [(x.actor,x.owner_id,str(x.amount)) for x in source['custodies']]] if source else None)
        return dict(values=values,fingerprint=fingerprint(state),source=source,parent=parent,target=target,view=view)

    def confirm(self,db,booking_id,values,*,request_key,expected,confirmed=False,money_moved=False):
        if not confirmed: raise ValueError('Confirme la revisión de la operación.')
        values=self.normalize(values);key=request_id(request_key);digest=fingerprint([booking_id,values])
        with financial_transaction(db):
            previous=db.scalar(select(Op).where(Op.request_key==key))
            if previous:
                if previous.fingerprint!=digest: raise ValueError('La solicitud ya se utilizó con otros datos.')
                return previous
            review=self.preview(db,booking_id,values)
            if review['fingerprint']!=expected: raise ValueError('Los saldos han cambiado. Revise nuevamente.')
            kind=values['kind'];amount=Decimal(values['amount']);effective=date.fromisoformat(values['effective_date'])
            op=Op(booking_id=booking_id,kind=kind,amount=amount,effective_date=effective,reason=values['reason'],evidence=values['evidence'],
                source_allocation_id=values['source_allocation_id'],parent_id=values['parent_id'],target_charge_id=values['target_charge_id'],
                request_key=key,fingerprint=digest,reviewed_state=expected,snapshot={'values':values,'before':{k:str(v) for k,v in review['view']['summary'].items()}})
            if kind=='extraordinary':
                result=self.finance.create_charge(db,booking_id,'extraordinary',values['concept'],effective,amount,
                    service_period_start=effective,service_period_end=effective+timedelta(days=1),reason=values['reason'],_commit=False)
                if not result.success: raise ValueError(result.message)
                charge=result.data;charge.lifecycle='posted';charge.posted_at=self.finance._now();db.flush();op.target_charge_id=charge.id
            elif kind=='refund':
                if not money_moved: raise ValueError('Confirme que la devolución se ha efectuado realmente. La autorización no mueve dinero.')
                original=review['source']['payment']
                payment=Payment(booking_id=booking_id,effective_date=effective,amount=amount,currency='EUR',direction='refund',
                    method=values['method'],external_reference=values['reference'],notes=values['reason'],corrects_payment_id=original.id,
                    lifecycle='posted',posted_at=self.finance._now())
                db.add(payment);db.flush();op.payment_id=payment.id
                op.snapshot={**op.snapshot,'custody':{'actor':review['source']['custodies'][0].actor,'owner_id':review['source']['custodies'][0].owner_id}}
                db.add(op);db.flush()
                # The immutable decision creates its allocation atomically in SQL.
            elif kind=='apply':
                existing=db.scalar(select(PaymentAllocation).where(PaymentAllocation.payment_id==review['source']['payment'].id,PaymentAllocation.charge_id==op.target_charge_id))
                allocation_id=existing.id if existing else (db.scalar(select(func.max(PaymentAllocation.id))) or 0)+1
                op.snapshot={**op.snapshot,'target_before':str(existing.amount if existing else ZERO)}
                op.target_allocation_id=allocation_id
                db.add(op);db.flush() # SQL applies the exact movement with its decision.
                if existing: db.refresh(existing)
            db.add(op)
        return op

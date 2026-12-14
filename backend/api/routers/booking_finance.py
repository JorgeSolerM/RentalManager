from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from backend.core.business_time import business_today
from backend.database.session import get_db
from backend.models.booking import Booking
from backend.services.financial_service import FinancialService
from backend.services.manual_payment_service import ManualPaymentService, METHODS, ALL_METHODS
from backend.services.sepa_collection_service import SepaCollectionService
from backend.services.collection_plan_service import CollectionPlanService
from backend.services.payment_assignment_service import PaymentAssignmentService
from backend.services import payment_reference
from backend.services.payment_correction_service import PaymentCorrectionService
from backend.services.financial_account_view import account_view, movement_label
from backend.services.booking_economic_service import BookingEconomicService, KINDS


router = APIRouter(prefix="/bookings")
templates = Jinja2Templates(directory="backend/templates")
service = FinancialService()
manual_payments = ManualPaymentService()


def _payment_db(request: Request, db: Session = Depends(get_db)):
    """Attach the private journal only to ordinary local payment requests."""
    if getattr(request.state, 'admin_remote', None) is False:
        url = db.get_bind().engine.url
        if url.get_backend_name() == 'sqlite' and url.database and Path(url.database).is_absolute():
            db.info['reference_log'] = payment_reference.log_path(Path(url.database))
    return db


def _reference_context(db, booking_id):
    try:
        return payment_reference.reference_context(db, booking_id)
    except (ValueError, OSError):
        raise HTTPException(409, 'No se pudo verificar el historial de referencias.') from None


def _inclusive_period_end(period_end):
    """Format helper only; stored service periods remain half-open [start, end)."""
    return period_end - timedelta(days=1)


def _booking(db: Session, booking_id: int) -> Booking:
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(404, "Reserva no encontrada.")
    return booking


def _redirect(booking_id: int, kind: str, message: str):
    return RedirectResponse(
        f"/bookings/{booking_id}/finance?{kind}={message}", status_code=303
    )


@router.get("/{booking_id}/finance")
def booking_finance(
    request: Request,
    booking_id: int,
    use_legacy_price: bool = False,
    db: Session = Depends(_payment_db),
):
    booking = _booking(db, booking_id)
    terms_versions = service.repository.list_terms(db, booking_id)
    latest_terms = terms_versions[-1] if terms_versions else None
    confirmed_terms = next(
        (item for item in reversed(terms_versions) if item.status == "confirmed"),
        None,
    )
    charges = service.repository.list_charges(db, booking_id)
    deposit_generated = any(
        charge.type == "security_deposit" and charge.lifecycle != "void"
        for charge in charges
    )
    balances = {charge.id: service.charge_balance(db, charge.id) for charge in charges}
    summary = service.booking_summary(db, booking_id)
    generation_state = service.generation_state(db, booking, confirmed_terms)
    preview = []
    preview_error = None
    if confirmed_terms is not None:
        try:
            preview = service.preview_for_booking(booking, confirmed_terms)
        except ValueError as error:
            preview_error = str(error)
    tenants = [
        party for party in booking.parties if party.role == "tenant"
    ]
    payers = [
        party for party in booking.parties if party.role == "payer"
    ]
    legacy = service.legacy_price_candidate(db, booking_id)
    suggested_rent = (
        legacy.amount if use_legacy_price and legacy is not None else None
    )
    total_expected = sum((row.amount for row in preview), Decimal("0.00"))
    if confirmed_terms is not None and service.deposit_in_scope(booking):
        total_expected += confirmed_terms.deposit_agreed
    payments = manual_payments.history(db, booking_id)
    account = account_view(db, charges, balances, payments, business_today())
    corrections = PaymentCorrectionService()
    history = corrections.history(db, booking_id)
    editable_receipts = set()
    if not getattr(request.state, 'admin_remote', False):
        for payment in payments:
            if corrections.assignments.payment_blocker(db, payment):
                continue
            if not corrections.form(db, booking_id, payment.id)['blockers']:
                editable_receipts.add(payment.id)
    return templates.TemplateResponse(
        request=request,
        name="pages/booking_finance.html",
        context={
            "request": request,
            "booking": booking,
            "deposit_view": BookingEconomicService().deposits(db, booking_id),
            "economic_kinds": KINDS,
            "terms_versions": terms_versions,
            "latest_terms": latest_terms,
            "confirmed_terms": confirmed_terms,
            "charges": charges,
            "deposit_generated": deposit_generated,
            "balances": balances,
            "summary": summary,
            "generation_state": generation_state,
            "preview": preview,
            "preview_error": preview_error,
            "tenants": tenants,
            "payers": payers,
            "legacy": legacy,
            "suggested_rent": suggested_rent,
            "total_expected": total_expected,
            "deposit_in_scope": service.deposit_in_scope(booking),
            "today": business_today(),
            "inclusive_period_end": _inclusive_period_end,
            "payments": payments,
            "unassigned_receipts": PaymentAssignmentService().unassigned(db, booking_id),
            "editable_receipts": editable_receipts,
            "corrections": history,
            **_reference_context(db, booking_id),
            "corrections_by_original": {c.original_payment_id:c for c in history},
            "account": account,
            "movement_label": movement_label,
            "plan_token": CollectionPlanService().review_token(booking, confirmed_terms) if confirmed_terms and not preview_error else None,
            "payment_methods": ALL_METHODS,
            "sepa_warnings": SepaCollectionService().booking_warnings(db, booking_id),
        },
        headers={"Cache-Control": "private, no-store"},
    )


@router.post('/{booking_id}/finance/plan')
def generate_collection_plan(booking_id: int, terms_id: int = Form(...),
        review_token: str = Form(''), confirm_plan: str = Form(''),
        include_deposit: bool = Form(False), db: Session = Depends(get_db)):
    from urllib.parse import quote
    try:
        if confirm_plan != 'yes':
            raise ValueError('Confirme que ha revisado el plan y su contabilización.')
        CollectionPlanService().generate(db, booking_id, terms_id, review_token=review_token,
                                         include_deposit=include_deposit)
        return _redirect(booking_id, 'success', 'financial_charges_posted')
    except ValueError as error:
        db.rollback()
        # Rendered by the finance page, not an unhandled JSON validation response.
        return RedirectResponse(f'/bookings/{booking_id}/finance?plan_error={quote(str(error))}', status_code=303)
    except SQLAlchemyError:
        db.rollback()
        return RedirectResponse(f'/bookings/{booking_id}/finance?plan_error=No+se+pudo+generar+el+plan.+La+operación+se+ha+revertido.', status_code=303)


def payment_page(request, db, booking_id, *, values=None, rows=None, error=None, status=200):
    return templates.TemplateResponse(request=request, name='pages/booking_payment.html',
        context={'booking':_booking(db,booking_id), 'today':business_today(), 'methods':METHODS,
            'values':values or {}, 'rows':rows, 'error':error, 'request_key':str(uuid4()),
            'warnings':SepaCollectionService().booking_warnings(db,booking_id)},
        status_code=status, headers={'Cache-Control':'private, no-store'})


@router.get('/{booking_id}/finance/payments/new')
def new_payment(request:Request, booking_id:int, db:Session=Depends(get_db)):
    return payment_page(request,db,booking_id)


@router.post('/{booking_id}/finance/payments/{action}')
async def register_manual_payment(request:Request, booking_id:int, action:str, db:Session=Depends(get_db)):
    _booking(db,booking_id)
    form=await request.form()
    values={key:str(form.get(key,'')) for key in ('amount','effective_date','method','reference','notes')}
    try:
        try:
            amount=service._money(values['amount'],allow_zero=False)
            effective=date.fromisoformat(values['effective_date'])
        except (ValueError, TypeError, ArithmeticError):
            raise ValueError('Revise el importe y la fecha del cobro.') from None
        if values['method'] not in METHODS or effective > business_today():
            raise ValueError('Revise el método y la fecha efectiva del cobro.')
        if action=='preview':
            rows, _ = manual_payments.propose(db,booking_id,amount)
            return payment_page(request,db,booking_id,values=values,rows=rows)
        if action!='register': raise ValueError('Acción no válida.')
        pairs=[]
        try:
            for key,value in form.multi_items():
                if key.startswith('allocation_') and value and Decimal(str(value)) != 0:
                    pairs.append((int(key.removeprefix('allocation_')),str(value)))
        except (ValueError, ArithmeticError):
            raise ValueError('Distribución no válida.') from None
        manual_payments.register(db,booking_id,amount=amount,effective_date=effective,
            method=values['method'],allocations=pairs,request_key=str(form.get('request_key','')),
            reference=values['reference'],notes=values['notes'],allow_unallocated=form.get('allow_unallocated')=='yes')
        return RedirectResponse(f'/bookings/{booking_id}/finance',status_code=303)
    except ValueError as error:
        db.rollback()
        return payment_page(request,db,booking_id,values=values,error=str(error),status=400)
    except SQLAlchemyError:
        db.rollback()
        return payment_page(request,db,booking_id,values=values,error='No se pudo registrar el pago. La operación se ha revertido íntegramente.',status=500)


@router.post("/{booking_id}/finance/terms")
def save_financial_terms(
    booking_id: int,
    monthly_rent: Decimal = Form(...),
    deposit_agreed: Decimal = Form(Decimal("0.00")),
    usual_due_day: int = Form(1),
    db: Session = Depends(get_db),
):
    booking = _booking(db, booking_id)
    latest = service.repository.latest_terms(db, booking_id)
    if latest is not None and latest.status == "draft":
        result = service.update_terms_draft(
            db,
            latest.id,
            effective_from=booking.check_in,
            effective_until=None,
            monthly_rent=monthly_rent,
            deposit_agreed=deposit_agreed,
            usual_due_day=usual_due_day,
            currency="EUR",
        )
    elif latest is None:
        result = service.create_terms_draft(
            db,
            booking_id,
            booking.check_in,
            monthly_rent,
            deposit_agreed=deposit_agreed,
            usual_due_day=usual_due_day,
        )
    else:
        return _redirect(booking_id, "error", "financial_terms_immutable")
    return _redirect(
        booking_id,
        "success" if result.success else "error",
        "financial_terms_saved" if result.success else result.message,
    )


@router.post("/{booking_id}/finance/terms/{terms_id}/confirm")
def confirm_financial_terms(
    booking_id: int, terms_id: int, db: Session = Depends(get_db)
):
    terms = service.repository.get_terms(db, terms_id)
    if terms is None or terms.booking_id != booking_id:
        raise HTTPException(404, "Condiciones económicas no encontradas.")
    result = service.confirm_terms(db, terms_id)
    return _redirect(
        booking_id,
        "success" if result.success else "error",
        "financial_terms_confirmed" if result.success else result.message,
    )


@router.post("/{booking_id}/finance/generate")
def generate_financial_charges(
    booking_id: int,
    terms_id: int = Form(...),
    include_deposit: bool = Form(False),
    db: Session = Depends(get_db),
):
    result = service.generate_booking_charges(
        db, booking_id, terms_id, include_deposit=include_deposit
    )
    return _redirect(
        booking_id,
        "success" if result.success else "error",
        "financial_charges_generated" if result.success else result.message,
    )


@router.post("/{booking_id}/finance/regenerate")
def regenerate_financial_charges(
    booking_id: int,
    terms_id: int = Form(...),
    include_deposit: bool = Form(False),
    db: Session = Depends(get_db),
):
    result = service.regenerate_draft_charges(
        db, booking_id, terms_id, include_deposit=include_deposit
    )
    return _redirect(
        booking_id,
        "success" if result.success else "error",
        "financial_charges_regenerated" if result.success else result.message,
    )


@router.post("/{booking_id}/finance/post")
def post_financial_charges(booking_id: int, db: Session = Depends(get_db)):
    _booking(db, booking_id)
    result = service.post_generated_drafts(db, booking_id)
    return _redirect(
        booking_id,
        "success" if result.success else "error",
        "financial_charges_posted" if result.success else result.message,
    )


@router.get("/{booking_id}/finance/start")
def review_economic_start(request: Request, booking_id: int, month: str = "", db: Session = Depends(get_db)):
    from backend.services.economic_start_service import EconomicStartService
    booking = _booking(db, booking_id)
    view, error = None, None
    try:
        start = date.fromisoformat(month + '-01')
        view = EconomicStartService().preview(db, booking_id, start)
    except ValueError as exc:
        error = str(exc)
    return templates.TemplateResponse(request=request, name='pages/economic_start.html',
        context={'booking': booking, 'view': view, 'error': error, 'month': month},
        headers={'Cache-Control': 'private, no-store'})


@router.post("/{booking_id}/finance/start")
def confirm_economic_start(request: Request, booking_id: int, month: str = Form(...),
        expected: str = Form(''), confirmed: str = Form(''), replace_drafts: str = Form(''),
        db: Session = Depends(get_db)):
    from backend.services.economic_start_service import EconomicStartService
    try:
        EconomicStartService().confirm(db, booking_id, date.fromisoformat(month + '-01'), expected,
            confirmed=confirmed == 'yes', replace_drafts=replace_drafts == 'yes')
        return RedirectResponse(f'/bookings/{booking_id}/finance', status_code=303)
    except ValueError as exc:
        booking = _booking(db, booking_id)
        return templates.TemplateResponse(request=request, name='pages/economic_start.html',
            context={'booking': booking, 'view': None, 'error': str(exc), 'month': month}, status_code=409,
            headers={'Cache-Control': 'private, no-store'})


def assignment_page(request, db, booking_id, payment_id, *, view=None, review=None, error=None, status=200):
    booking = _booking(db, booking_id)
    try:
        view = view or PaymentAssignmentService().form(db, booking_id, payment_id)
    except ValueError:
        raise HTTPException(404, 'Cobro no encontrado en esta reserva.') from None
    return templates.TemplateResponse(request=request, name='pages/payment_assignment.html',
        context={'booking':booking, 'view':view, 'review':review, 'error':error,
                 'request_key':str(uuid4()), 'payment_methods':ALL_METHODS,
                 'can_correct': not getattr(request.state, 'admin_remote', False) and not view.get('blocker')
                                and not PaymentCorrectionService().form(db, booking_id, payment_id)['blockers'],
                 **_reference_context(db, booking_id),
                 'corrections':PaymentCorrectionService().history(db, booking_id)},
        status_code=status, headers={'Cache-Control':'private, no-store'})


@router.get('/{booking_id}/finance/payments/{payment_id}/assign')
def assign_payment_page(request:Request, booking_id:int, payment_id:int, db:Session=Depends(_payment_db)):
    return assignment_page(request,db,booking_id,payment_id)


@router.post('/{booking_id}/finance/payments/{payment_id}/assign/{action}')
async def assign_payment_action(request:Request, booking_id:int, payment_id:int, action:str, db:Session=Depends(_payment_db)):
    _booking(db,booking_id)
    form=await request.form()
    assignments=PaymentAssignmentService()
    try:
        pairs=[]
        try:
            for key,value in form.multi_items():
                if key.startswith('allocation_') and str(value).strip() and Decimal(str(value)) != 0:
                    pairs.append((int(key.removeprefix('allocation_')),str(value)))
        except (ValueError,ArithmeticError):
            raise ValueError('Revise los importes de asignación.') from None
        if action=='preview':
            review=assignments.preview(db,booking_id,payment_id,pairs)
            return assignment_page(request,db,booking_id,payment_id,view=review,review=review)
        if action!='confirm':
            raise ValueError('Acción no válida.')
        assignments.confirm(db,booking_id,payment_id,pairs,request_key=str(form.get('request_key','')),
            expected=str(form.get('expected','')),confirmed=form.get('confirmed')=='yes')
        return RedirectResponse(f'/bookings/{booking_id}/finance/payments/{payment_id}/assign?assigned=1',status_code=303)
    except ValueError as exc:
        db.rollback()
        return assignment_page(request,db,booking_id,payment_id,error=str(exc),status=409)


def correction_page(request, db, booking_id, payment_id, kind, *, values=None, review=None, error=None, status=200):
    booking=_booking(db,booking_id)
    if kind == 'reference' and (not db.info.get('reference_log') or getattr(request.state, 'admin_remote', False)):
        raise HTTPException(403, 'Solo revisión local.')
    if kind not in ('void','replace','reference'):raise HTTPException(404,'Acción no encontrada.')
    try:view=PaymentCorrectionService().form(db,booking_id,payment_id)
    except ValueError:raise HTTPException(404,'Cobro no encontrado en esta reserva.') from None
    return templates.TemplateResponse(request=request,name='pages/payment_correction.html',
        context={'booking':booking,'view':view,'review':review,'kind':kind,'values':values or {},
                 'error':error,'request_key':str(uuid4()),**_reference_context(db, booking_id),'corrections':view['history'],'payment_methods':ALL_METHODS},
        status_code=status,headers={'Cache-Control':'private, no-store'})


@router.get('/{booking_id}/finance/payments/{payment_id}/correction')
def correction_form(request:Request, booking_id:int, payment_id:int, kind:str='replace', db:Session=Depends(_payment_db)):
    return correction_page(request,db,booking_id,payment_id,kind)


@router.post('/{booking_id}/finance/payments/{payment_id}/correction/{action}')
async def correct_payment(request:Request, booking_id:int, payment_id:int, action:str, db:Session=Depends(_payment_db)):
    _booking(db,booking_id)
    form=await request.form();kind=str(form.get('kind','replace'))
    if len(form.getlist('kind')) > 1:
        raise HTTPException(409, 'El tipo de corrección debe ser único.')
    values={str(k):str(v) for k,v in form.multi_items() if k in ('amount','reason') or k.startswith('allocation_')}
    try:
        if kind == 'reference':
            if not db.info.get('reference_log') or getattr(request.state, 'admin_remote', False):
                raise HTTPException(403, 'Solo revisión local.')
            allowed = {'kind', 'reference', 'reason', 'confirmed', 'expected', 'request_key', '_rm_csrf'}
            if any(k not in allowed or len(form.getlist(k)) != 1 for k in form):
                raise ValueError('Solo se permite corregir la referencia.')
            values['reference'] = str(form.get('reference', '')).strip()
            args = (db, booking_id, payment_id, values['reference'], values.get('reason', '').strip())
            if action == 'preview':
                return correction_page(request, db, booking_id, payment_id, kind, values=values,
                                       review=payment_reference.preview(*args))
            if action != 'confirm':
                raise ValueError('Acción no válida.')
            payment_reference.confirm(*args, form)
            return RedirectResponse(f'/bookings/{booking_id}/finance/payments/{payment_id}/assign', status_code=303)
        if 'reference' in form:
            raise ValueError('Revise la referencia por separado.')
        pairs=[] if form.get('distribution_present')=='yes' else None
        if pairs is not None:
            try:
                for key,value in form.multi_items():
                    if key.startswith('allocation_'):pairs.append((int(key.removeprefix('allocation_')),str(value) or '0'))
            except ValueError:raise ValueError('Distribución no válida.') from None
        args=dict(kind=kind,reason=values.get('reason',''),pairs=pairs,redistributed=form.get('redistributed')=='yes')
        if kind == 'replace':
            args['amount'] = values.get('amount')
        service=PaymentCorrectionService()
        if action=='preview':
            review=service.preview(db,booking_id,payment_id,**args)
            return correction_page(request,db,booking_id,payment_id,kind,values=values,review=review)
        if action!='confirm':raise ValueError('Acción no válida.')
        operation=service.confirm(db,booking_id,payment_id,**args,request_key=str(form.get('request_key','')),
            expected=str(form.get('expected','')),confirmed=form.get('confirmed')=='yes')
        target=operation.replacement_payment_id or operation.original_payment_id
        return RedirectResponse(f'/bookings/{booking_id}/finance/payments/{target}/assign',status_code=303)
    except ValueError as exc:
        db.rollback()
        return correction_page(request,db,booking_id,payment_id,kind,values=values,error=str(exc),status=409)


def economic_operation_page(request,db,booking_id,values,*,review=None,error=None,status_code=200):
    if getattr(request.state,'admin_remote',False):
        raise HTTPException(403,'Operación disponible únicamente en administración local.')
    booking=_booking(db,booking_id)
    finance=BookingEconomicService()
    return templates.TemplateResponse(request=request,name='pages/booking_economic_operation.html',context=dict(
        request=request,booking=booking,values=values,review=review,error=error,kinds=KINDS,
        deposit_view=finance.deposits(db,booking_id),today=business_today(),
        target_charges=[c for c in service.repository.list_charges(db,booking_id) if c.lifecycle=='posted'
            and c.direction=='debit' and c.type not in ('security_deposit','reservation_deposit','deposit_retention')
            and service.charge_balance(db,c.id).outstanding_amount>0]),status_code=status_code,
        headers={'Cache-Control':'private, no-store'})

@router.get('/{booking_id}/finance/operations/new')
def new_economic_operation(request:Request,booking_id:int,kind:str='extraordinary',db:Session=Depends(get_db)):
    if kind not in KINDS: raise HTTPException(400,'Operación no válida.')
    return economic_operation_page(request,db,booking_id,dict(kind=kind,request_key=str(uuid4()),effective_date=str(business_today())))

@router.post('/{booking_id}/finance/operations/{action}')
async def submit_economic_operation(request:Request,booking_id:int,action:str,db:Session=Depends(get_db)):
    if getattr(request.state,'admin_remote',False): raise HTTPException(403,'Modo consulta.')
    values=dict(await request.form())
    if action not in ('review','confirm'): raise HTTPException(404)
    try:
        if action=='review':
            review=BookingEconomicService().preview(db,booking_id,values)
            return economic_operation_page(request,db,booking_id,values,review=review)
        BookingEconomicService().confirm(db,booking_id,values,request_key=values.get('request_key'),
            expected=values.get('expected'),confirmed=values.get('confirmed')=='yes',money_moved=values.get('money_moved')=='yes')
        return RedirectResponse(f'/bookings/{booking_id}/finance?operation_saved=1',303)
    except (ValueError,SQLAlchemyError) as exc:
        db.rollback()
        message=str(exc) if isinstance(exc,ValueError) else 'La operación no es compatible con el historial o los saldos actuales. No se ha registrado ningún cambio.'
        return economic_operation_page(request,db,booking_id,values,error=message,status_code=400)

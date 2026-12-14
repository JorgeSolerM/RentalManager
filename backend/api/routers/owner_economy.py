"""Private administrative expenses and owner settlements."""
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, FileResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from backend.database.session import get_db
from backend.models.owner import Owner
from backend.models.provider import Provider
from backend.models.property import Property
from backend.models.payment import Payment
from backend.models.owner_bank_account import OwnerBankAccount
from backend.models.owner_settlement import Expense, ExpenseCategory, ManagementFeeTerms, OwnerSettlement, OwnerPayout
from backend.services.expense_correction_service import ExpenseCorrectionService
from backend.services.expense_service import ExpenseService, request_id
from backend.services.expense_category_service import ExpenseCategoryService
from backend.services.owner_settlement_service import OwnerSettlementService
from backend.services.settlement_selection_service import SettlementSelectionService
from backend.core.business_time import business_today

router = APIRouter()
templates = Jinja2Templates(directory="backend/templates")
expenses, settlements = ExpenseService(), OwnerSettlementService()
property_selection = SettlementSelectionService()


def page(request, db, mode, **context):
    if mode == 'expense_new':
        context['categories'] = ExpenseCategoryService().list(db, active_only=True)
        context['providers'] = list(db.scalars(select(Provider).where(Provider.active == True).order_by(Provider.legal_name)))
    if mode == 'expense':
        item = context['item']
        context['ownership_info'] = expense_ownership_info(db, item.property_id, item.expense_date)
        context['category'] = db.get(ExpenseCategory, item.category_id)
        corrections = ExpenseCorrectionService()
        context['expense_history'] = corrections.history(db, item.id)
        if item.lifecycle == 'posted' and not getattr(request.state, 'admin_remote', False):
            context['expense_actions'] = corrections.available_actions(
                db, item, context['payments'], context['expense_history'])
    return templates.TemplateResponse(request=request, name="pages/owner_economy.html", context={
        "request": request, "mode": mode, "today": business_today(), "key": str(uuid4()),
        "owners": list(db.scalars(select(Owner).order_by(Owner.legal_name))),
        "properties": list(db.scalars(select(Property).order_by(Property.name))), **context})


@router.get("/expenses")
def expense_list(request: Request, db=Depends(get_db)):
    rows = [(e, expenses.balance(db, e.id)) for e in expenses.list(db)]
    return page(request, db, "expenses", rows=rows)


@router.get("/expenses/new")
def expense_new(request: Request, db=Depends(get_db)):
    return page(request, db, "expense_new", values={'provider_id':request.query_params.get('provider_id',''), 'request_key':str(uuid4())})


def expense_ownership_info(db, property_id, economic_date):
    if db.get(Property, property_id) is None:
        return {'owners': [], 'warning': 'Finca no encontrada.'}
    try:
        relations = settlements.ownership(db, property_id, economic_date)
        owners = {o.id: o.name for o in db.scalars(select(Owner).where(Owner.id.in_([r.owner_id for r in relations])))}
        return {'owners': [{'id': r.owner_id, 'name': owners[r.owner_id], 'percentage': str(r.ownership_percentage)} for r in relations], 'warning': None}
    except ValueError as exc:
        return {'owners': [], 'warning': 'Requiere revisión de titularidad. ' + str(exc)}


@router.get('/expenses/ownership')
def expense_ownership(property_id: int, expense_date: date, db=Depends(get_db)):
    return expense_ownership_info(db, property_id, expense_date)


@router.post("/expenses/new")
async def expense_create(request: Request, db=Depends(get_db)):
    f = await request.form()
    try:
        imputation = f.get('imputation', 'property')
        if imputation not in {'property', 'owner'}:
            raise ValueError('Revise la imputación del gasto.')
        owner_id = None
        if imputation == 'owner':
            if not f.get('owner_id'):
                raise ValueError('Seleccione el propietario específico.')
            owner_id = int(f['owner_id'])
        item = expenses.create(db, request_key=str(f.get('request_key','')), property_id=int(f["property_id"]), category_id=int(f["category_id"]),
            expense_date=date.fromisoformat(f["expense_date"]), concept=f["concept"], base_amount=f["base_amount"],
            vat_rate=f["vat_rate"], withholding_rate=f["withholding_rate"],
            owner_id=owner_id, borne_by=f.get('borne_by','owner'), notes=f.get("notes"),
            provider_id=int(f['provider_id']) if f.get('provider_id') else None)
        return RedirectResponse(f"/expenses/{item.id}", 303)
    except (ValueError, KeyError) as exc:
        return page(request, db, "expense_new", error=str(exc), values=dict(f))


@router.get("/expenses/{expense_id}")
def expense_detail(request: Request, expense_id: int, db=Depends(get_db)):
    item = db.get(Expense, expense_id)
    if item is None:
        raise HTTPException(404)
    return page(request, db, "expense", item=item, balance=expenses.balance(db, item.id), payments=expenses.payments(db, item.id))


@router.post("/expenses/{expense_id}/payments")
async def expense_pay(request: Request, expense_id: int, db=Depends(get_db)):
    f = await request.form()
    try:
        original = str(f.get("corrects_id", ""))
        if original and (not original.isdecimal() or int(original) < 1):
            raise ValueError("Seleccione un pago original válido para la devolución.")
        expenses.pay(db, expense_id, effective_date=date.fromisoformat(f["effective_date"]), amount=f["amount"],
            paid_by=f["paid_by"], paid_by_owner_id=int(f["paid_by_owner_id"]) if f.get("paid_by_owner_id") else None,
            method=f["method"], request_key=f["request_key"], reference=f.get("reference"),
            corrects_id=int(original) if original else None)
        return RedirectResponse(f"/expenses/{expense_id}", 303)
    except (ValueError, KeyError) as exc:
        values = {name: str(f[name]) for name in (
            "corrects_id", "effective_date", "amount", "paid_by", "paid_by_owner_id", "method", "reference"
        ) if name in f}
        try:
            values["request_key"] = request_id(f.get("request_key"))
        except ValueError:
            pass  # The template supplies a fresh key only if the submitted one was invalid.
        return page(request, db, "expense", item=db.get(Expense, expense_id), error=str(exc), values=values,
                    balance=expenses.balance(db, expense_id), payments=expenses.payments(db, expense_id))


@router.get("/settlements")
def settlement_list(request: Request, db=Depends(get_db)):
    from backend.services.owner_payout_balance_service import OwnerPayoutBalanceService
    items = list(db.scalars(select(OwnerSettlement).order_by(OwnerSettlement.id.desc())))
    balances = OwnerPayoutBalanceService()
    pending = {item.id: balances.summary(db, item)['remaining']
               for item in items if item.status == 'closed'}
    return page(request, db, "settlements", items=items, pending=pending)


@router.get("/settlements/new")
def settlement_new(request: Request, db=Depends(get_db)):
    return selection_page(request, db, request.query_params)


def selection_period(values):
    default = (business_today().replace(day=1) - timedelta(days=1)).strftime('%Y-%m')
    month = values.get('month') or default
    start = date.fromisoformat(month + '-01')
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return month, start, end


def selection_page(request, db, values, error=None):
    try:
        month, start, end = selection_period(values)
    except ValueError:
        month, start, end = selection_period({})
        error = error or 'Mes no válido.'
    return page(request, db, 'settlement_new', month=month, error=error,
                choices=property_selection.catalog(db, start, end))


async def selection(request, db):
    f = await request.form()
    owner_id, start, end = int(f["owner_id"]), date.fromisoformat(f["start"]), date.fromisoformat(f["end"])
    properties = [int(v) for v in f.getlist("property_id")]
    excluded = []
    if f.get("selection_present"):
        all_keys = settlements.preview(db, owner_id, start, end, properties)["rows"]
        included = set(f.getlist("include"))
        excluded = [r["key"] for r in all_keys if r["kind"] != "prior_balance" and r["key"] not in included]
    return f, owner_id, start, end, properties, excluded


@router.post("/settlements/preview")
async def settlement_preview(request: Request, db=Depends(get_db)):
    f = await request.form()
    try:
        month, start, end = selection_period(f)
        result = property_selection.preview(db, start, end, f.getlist('property_id'),
            {k[7:]:v for k,v in f.items() if k.startswith('assign_')},
            {k[10:]:v for k,v in f.items() if k.startswith('operation_') and v})
        return page(request, db, 'selection_preview', batch=result, month=month)
    except (ValueError, KeyError) as exc:
        return selection_page(request, db, f, str(exc))


@router.post('/settlements/drafts')
async def settlement_drafts(request: Request, db=Depends(get_db)):
    f = await request.form()
    try:
        _, start, end = selection_period(f)
        items = property_selection.save_drafts(db, start, end, f.getlist('property_id'),
                                               f['fingerprint'], f['request_key'],
            {k[7:]:v for k,v in f.items() if k.startswith('assign_')},
            {k[10:]:v for k,v in f.items() if k.startswith('operation_') and v})
        return page(request, db, 'drafts_created', created=items)
    except (ValueError, KeyError) as exc:
        return selection_page(request, db, f, str(exc))


@router.post('/settlements/individual-preview')
async def settlement_individual_preview(request: Request, db=Depends(get_db)):
    try:
        _, owner, start, end, properties, excluded = await selection(request, db)
        view = settlements.preview(db, owner, start, end, properties, excluded)
        return page(request, db, "preview", view=view)
    except (ValueError, KeyError) as exc:
        return selection_page(request, db, {}, str(exc))


@router.post("/settlements/draft")
async def settlement_draft(request: Request, db=Depends(get_db)):
    try:
        f, owner, start, end, properties, excluded = await selection(request, db)
        item = settlements.save_draft(db, owner_id=owner, start=start, end=end, property_ids=properties,
            excluded=excluded, expected=f["fingerprint"], request_key=f["request_key"])
        return RedirectResponse(f"/settlements/{item.id}", 303)
    except (ValueError, KeyError) as exc:
        return selection_page(request, db, {}, str(exc))


@router.get("/settlements/terms")
def terms_page(request: Request, db=Depends(get_db)):
    return page(request, db, "terms", terms=list(db.scalars(select(ManagementFeeTerms))))


@router.post("/settlements/terms")
async def terms_create(request: Request, db=Depends(get_db)):
    f = await request.form()
    try:
        settlements.add_terms(db, property_id=int(f["property_id"]), owner_id=int(f["owner_id"]),
            effective_from=date.fromisoformat(f["effective_from"]),
            effective_until=date.fromisoformat(f["effective_until"]) if f.get("effective_until") else None,
            percentage=f["percentage"], vat_rate=f["vat_rate"], withholding_rate=f["withholding_rate"])
        return RedirectResponse("/settlements/terms", 303)
    except (ValueError, KeyError) as exc:
        return page(request, db, "terms", error=str(exc), terms=list(db.scalars(select(ManagementFeeTerms))))


@router.get("/settlements/custody")
def custody_page(request: Request, db=Depends(get_db)):
    return page(request, db, "custody", payments=list(db.scalars(select(Payment).where(Payment.lifecycle == "posted", Payment.direction == "receipt"))))


@router.get("/settlements/ownership")
def ownership_page(request: Request, db=Depends(get_db)):
    return page(request, db, "ownership")


@router.post("/settlements/ownership")
async def ownership_version(request: Request, db=Depends(get_db)):
    f = await request.form()
    try:
        shares = [(int(key[6:]), value) for key,value in f.items() if key.startswith("share_") and value.strip()]
        settlements.version_ownership(db, int(f["property_id"]), date.fromisoformat(f["effective_from"]), shares)
        return RedirectResponse("/settlements/ownership", 303)
    except (ValueError, KeyError) as exc:
        return page(request, db, "ownership", error=str(exc))


@router.post("/settlements/custody")
async def custody_save(request: Request, db=Depends(get_db)):
    f = await request.form()
    try:
        settlements.set_custody(db, int(f["payment_id"]), actor=f["actor"], owner_id=int(f["owner_id"]) if f.get("owner_id") else None)
        return RedirectResponse("/settlements/custody", 303)
    except (ValueError, KeyError) as exc:
        return page(request, db, "custody", error=str(exc), payments=list(db.scalars(select(Payment).where(Payment.direction == "receipt"))))


def detail(request, db, item, error=None):
    fee_summary = None
    if item.selection.get('billing'):
        from backend.services.fee_invoice_service import FeeInvoiceService
        fee_summary = FeeInvoiceService().summary(db, item.id)
    from backend.services.owner_payout_balance_service import OwnerPayoutBalanceService
    balance = OwnerPayoutBalanceService().summary(db, item)
    return page(request, db, "settlement", item=item, view=item.snapshot, error=error, fee_summary=fee_summary,
        payouts=balance['payouts'], payout_states=balance['states'], payout_operations=balance['operations'],
        transfer_balance=balance, paid=balance['paid'], gross_paid=balance['gross_paid'], returned=balance['returned'], remaining=balance['remaining'], payment_status=balance['status'],
        accounts=list(db.scalars(select(OwnerBankAccount).where(OwnerBankAccount.owner_id == item.owner_id,
            OwnerBankAccount.active == True, OwnerBankAccount.receives_settlements == True))))


@router.get("/settlements/{settlement_id}")
def settlement_detail(request: Request, settlement_id: int, db=Depends(get_db)):
    item = db.get(OwnerSettlement, settlement_id)
    if item is None:
        raise HTTPException(404)
    return detail(request, db, item)


@router.post("/settlements/{settlement_id}/close")
async def settlement_close(request: Request, settlement_id: int, db=Depends(get_db)):
    f = await request.form()
    try:
        settlements.close(db, settlement_id, f["fingerprint"])
        return RedirectResponse(f"/settlements/{settlement_id}", 303)
    except (ValueError, KeyError) as exc:
        item = db.get(OwnerSettlement, settlement_id)
        if item is None:
            raise HTTPException(404)
        return detail(request, db, item, str(exc))


@router.post("/settlements/{settlement_id}/payout")
async def settlement_payout(request: Request, settlement_id: int, db=Depends(get_db)):
    return await reviewed_payout_action(request,settlement_id,'preview',db)


@router.post('/settlements/{settlement_id}/documents')
def settlement_pdf_create(request: Request, settlement_id: int, db=Depends(get_db)):
    from backend.services.settlement_document_service import SettlementDocumentService, storage_for
    try:
        artifact = SettlementDocumentService(storage_for(db)).generate(db, settlement_id)
        return RedirectResponse(f"/settlements/{settlement_id}/documents/{artifact['version']}", 303)
    except ValueError as exc:
        item = db.get(OwnerSettlement, settlement_id)
        if item is None:
            raise HTTPException(404)
        return detail(request, db, item, str(exc))


@router.get('/settlements/{settlement_id}/documents/{version}')
def settlement_pdf_download(settlement_id: int, version: int, db=Depends(get_db)):
    from backend.services.settlement_document_service import SettlementDocumentService, storage_for
    try:
        artifact, path = SettlementDocumentService(storage_for(db)).download(db, settlement_id, version)
    except ValueError:
        raise HTTPException(404, 'Documento no disponible.')
    return FileResponse(path, media_type='application/pdf',
                        filename=f'liquidacion-{settlement_id}-v{artifact["version"]}.pdf',
                        headers={'Cache-Control':'private, no-store', 'X-Robots-Tag':'noindex, nofollow',
                                 'X-Content-Type-Options':'nosniff'})


def expense_review_page(request, db, expense_id, kind, payment_id=None, *, values=None, review=None, error=None, status=200):
    try:
        view = ExpenseCorrectionService().form(db, expense_id, kind, payment_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return templates.TemplateResponse(request=request, name='pages/expense_review.html', context={
        'view':view, 'review':review, 'values':values or {}, 'error':error, 'request_key':str(uuid4()),
        'categories':ExpenseCategoryService().list(db), 'expense_history':view['history']},
        status_code=status, headers={'Cache-Control':'private, no-store'})


@router.get('/expenses/{expense_id}/review')
def expense_review(request:Request, expense_id:int, kind:str='correct', payment_id:int|None=None, db=Depends(get_db)):
    return expense_review_page(request, db, expense_id, kind, payment_id)


@router.post('/expenses/{expense_id}/review/{action}')
async def expense_review_action(request:Request, expense_id:int, action:str, db=Depends(get_db)):
    form = await request.form()
    kind = str(form.get('kind',''))
    try:
        payment_id = int(form['payment_id']) if form.get('payment_id') else None
    except (ValueError,TypeError):
        raise HTTPException(400, 'Pago no válido.') from None
    values = {key:str(form.get(key,'')) for key in ('reason','base_amount','concept','category_id')}
    args = dict(kind=kind, reason=values['reason'])
    if kind == 'correct':args.update({key:values[key] for key in ('base_amount','concept','category_id')})
    if kind == 'payment_void':args['no_money_moved'] = form.get('no_money_moved') == 'yes'
    service = ExpenseCorrectionService()
    try:
        if action == 'preview':
            review = service.preview(db, expense_id, payment_id=payment_id, **args)
            return expense_review_page(request, db, expense_id, kind, payment_id, values=values, review=review)
        if action != 'confirm':raise ValueError('Acción no válida.')
        service.confirm(db, expense_id, payment_id=payment_id, **args, request_key=str(form.get('request_key','')),
                        expected=str(form.get('expected','')), confirmed=form.get('confirmed') == 'yes')
        return RedirectResponse(f'/expenses/{expense_id}',303)
    except LookupError as exc:
        db.rollback();raise HTTPException(404,str(exc)) from None
    except ValueError as exc:
        db.rollback()
        return expense_review_page(request, db, expense_id, kind, payment_id, values=values, error=str(exc), status=409)


# Administrative representations of owner payouts, never bank orders.
def payout_review_page(request,db,settlement_id,payout_id,kind='replace',review=None,error=None,status=200,values=None):
    from backend.services.owner_payout_correction_service import OwnerPayoutCorrectionService
    if kind not in ('void','replace'):raise HTTPException(400,'Operación no válida.')
    try:view=OwnerPayoutCorrectionService().form(db,settlement_id,payout_id)
    except LookupError as exc:raise HTTPException(404,str(exc)) from None
    except ValueError as exc:raise HTTPException(409,str(exc)) from None
    return templates.TemplateResponse(request=request,name='pages/payout_review.html',context=dict(view=view,kind=kind,review=review,error=error,values=values or {},request_key=str(uuid4())),status_code=status,headers={'Cache-Control':'private, no-store'})


@router.get('/settlements/{settlement_id}/payouts/{payout_id}/review')
def payout_review(request:Request,settlement_id:int,payout_id:int,kind:str='replace',db=Depends(get_db)):
    return payout_review_page(request,db,settlement_id,payout_id,kind)


@router.post('/settlements/{settlement_id}/payouts/{payout_id}/review/{action}')
async def payout_review_action(request:Request,settlement_id:int,payout_id:int,action:str,db=Depends(get_db)):
    from backend.services.owner_payout_correction_service import OwnerPayoutCorrectionService
    f=await request.form();kind=str(f.get('kind',''));s=OwnerPayoutCorrectionService()
    values={k:str(f.get(k,'')) for k in ('reason','amount','effective_date','reference')}
    args=dict(kind=kind,reason=values['reason'])
    if kind=='void':args['no_transfer']=f.get('no_transfer')=='yes'
    else:args.update({k:values[k] for k in ('amount','effective_date','reference')},same_transfer=f.get('same_transfer')=='yes')
    try:
        if any(k in f for k in ('owner_id','settlement_id','bank_account_id')):raise ValueError('No se puede cambiar beneficiario, cuenta ni liquidación en este circuito.')
        if action=='preview':
            review=s.preview(db,settlement_id,payout_id,**args)
            return payout_review_page(request,db,settlement_id,payout_id,kind,review=review,values=values)
        if action!='confirm':raise ValueError('Acción no válida.')
        # Only a trusted authentication integration may set this state; never a form field.
        operator_id=getattr(request.state,'operator_id',None)
        s.confirm(db,settlement_id,payout_id,**args,request_key=str(f.get('request_key','')),expected=str(f.get('expected','')),confirmed=f.get('confirmed')=='yes',operator_id=operator_id)
        return RedirectResponse(f'/settlements/{settlement_id}#payout-history',303)
    except LookupError as exc:
        db.rollback();raise HTTPException(404,str(exc)) from None
    except ValueError as exc:
        db.rollback();return payout_review_page(request,db,settlement_id,payout_id,kind,error=str(exc),status=409,values=values)


# Real credited bank returns, never bank instructions.
def payout_return_page(request, db, settlement_id, payout_id, review=None, error=None, status=200, values=None):
    from backend.services.owner_payout_return_service import OwnerPayoutReturnService
    try:
        view = OwnerPayoutReturnService().form(db, settlement_id, payout_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return templates.TemplateResponse(request=request, name='pages/payout_return.html',
        context=dict(view=view, review=review, error=error, values=values or {}, request_key=str(uuid4())),
        status_code=status, headers={'Cache-Control': 'private, no-store'})


@router.get('/settlements/{settlement_id}/payouts/{payout_id}/returns')
def payout_returns(request: Request, settlement_id: int, payout_id: int, db=Depends(get_db)):
    return payout_return_page(request, db, settlement_id, payout_id)


@router.post('/settlements/{settlement_id}/payouts/{payout_id}/returns/{action}')
async def payout_return_action(request: Request, settlement_id: int, payout_id: int, action: str, db=Depends(get_db)):
    from backend.services.owner_payout_return_service import OwnerPayoutReturnService
    f = await request.form()
    values = {k: str(f.get(k, '')) for k in ('amount', 'effective_date', 'bank_reference', 'bank_transaction_id', 'receiving_iban', 'reason')}
    args = dict(values, received=f.get('received') == 'yes')
    service = OwnerPayoutReturnService()
    try:
        if any(k in f for k in ('owner_id', 'settlement_id', 'bank_account_id')):
            raise ValueError('No se puede cambiar el propietario, la liquidación ni el destino del pago original.')
        if action == 'preview':
            review = service.preview(db, settlement_id, payout_id, **args)
            return payout_return_page(request, db, settlement_id, payout_id, review=review, values=values)
        if action != 'confirm':
            raise ValueError('Acción no válida.')
        service.confirm(db, settlement_id, payout_id, **args, request_key=str(f.get('request_key', '')),
            expected=str(f.get('expected', '')), confirmed=f.get('confirmed') == 'yes',
            operator_id=getattr(request.state, 'operator_id', None))
        return RedirectResponse(f'/settlements/{settlement_id}/payouts/{payout_id}/returns#history', 303)
    except LookupError as exc:
        db.rollback()
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        db.rollback()
        return payout_return_page(request, db, settlement_id, payout_id, error=str(exc), status=409, values=values)


# Private incident workflow: never orders bank transfers or recoveries.
def incident_page(request, db, settlement_id=None, incident_id=None, review=None, error=None, status=200, values=None, attribution=None, recovery_review=None):
    from backend.services.owner_transfer_incident_service import OwnerTransferIncidentService
    service=OwnerTransferIncidentService()
    try:
        detail=service.detail(db,incident_id) if incident_id else None
        settlement,balance=service.context(db,settlement_id) if not detail else (detail['settlement'],detail['balance'])
    except LookupError as exc:raise HTTPException(404,str(exc)) from None
    except ValueError as exc:raise HTTPException(409,str(exc)) from None
    from backend.services.owner_recovery_adjustment_service import OwnerRecoveryAdjustmentService
    recovery_decisions=OwnerRecoveryAdjustmentService().form(db,incident_id) if detail else None
    return templates.TemplateResponse(request=request,name='pages/transfer_incident.html',context=dict(settlement=settlement,balance=balance,detail=detail,review=review,error=error,values=values or {},attribution=attribution,recovery_review=recovery_review,recovery_decisions=recovery_decisions,owners=list(db.scalars(select(Owner).order_by(Owner.legal_name))),request_key=str(uuid4())),status_code=status,headers={'Cache-Control':'private, no-store'})


@router.get('/settlements/{settlement_id}/transfer-incidents/new')
def incident_new(request:Request,settlement_id:int,db=Depends(get_db)):
    kind=request.query_params.get('kind','wrong_recipient')
    return incident_page(request,db,settlement_id,values={'kind':kind})


@router.get('/transfer-incidents/{incident_id}')
def incident_detail(request:Request,incident_id:int,db=Depends(get_db)):
    return incident_page(request,db,incident_id=incident_id)


def incident_inputs(f):
    values={k:str(f.get(k,'')) for k in ('source_kind','kind','payout_id','duplicate_of_id','amount','effective_date','reference','bank_transaction_id','original_bank_id','source_iban','destination_iban','recipient_owner_id','recipient_description','reason','evidence')}
    values.update(allocations={key[5:]:str(f.get(key,'')) for key in f if key.startswith('fund_')},scope=f.getlist('scope'),executed=f.get('executed')=='yes',receipt_accredited=f.get('receipt_accredited')=='yes')
    return values


@router.post('/settlements/{settlement_id}/transfer-incidents/{action}')
async def incident_action(request:Request,settlement_id:int,action:str,db=Depends(get_db)):
    from backend.services.owner_transfer_incident_service import OwnerTransferIncidentService
    f=await request.form();inputs=incident_inputs(f);service=OwnerTransferIncidentService()
    try:
        if 'intended_owner_id' in f or 'settlement_id' in f:raise ValueError('No cambie el propietario o liquidación previstos.')
        if action=='preview':
            review=service.preview(db,settlement_id,**inputs)
            return incident_page(request,db,settlement_id,review=review,values=inputs)
        if action!='confirm':raise ValueError('Acción no válida.')
        row=service.confirm(db,settlement_id,**inputs,request_key=str(f.get('request_key','')),expected=str(f.get('expected','')),confirmed=f.get('confirmed')=='yes',operator_id=getattr(request.state,'operator_id',None))
        return RedirectResponse(f'/transfer-incidents/{row.id}',303)
    except LookupError as exc:
        db.rollback();raise HTTPException(404,str(exc)) from None
    except ValueError as exc:
        db.rollback();return incident_page(request,db,settlement_id,error=str(exc),status=409,values=inputs)


@router.post('/transfer-incidents/{incident_id}/attribute/{action}')
async def incident_attribute(request:Request,incident_id:int,action:str,db=Depends(get_db)):
    from backend.services.owner_transfer_incident_service import OwnerTransferIncidentService
    f=await request.form();service=OwnerTransferIncidentService();allocations={key[5:]:str(f.get(key,'')) for key in f if key.startswith('fund_')};reason=str(f.get('reason',''))
    try:
        if action=='preview':
            review=service.attribution_preview(db,incident_id,allocations=allocations,reason=reason)
            return incident_page(request,db,incident_id=incident_id,attribution=review)
        if action!='confirm':raise ValueError('Acción no válida.')
        service.attribute(db,incident_id,allocations=allocations,reason=reason,request_key=str(f.get('request_key','')),expected=str(f.get('expected','')),confirmed=f.get('confirmed')=='yes',operator_id=getattr(request.state,'operator_id',None))
        return RedirectResponse(f'/transfer-incidents/{incident_id}',303)
    except LookupError as exc:
        db.rollback();raise HTTPException(404,str(exc)) from None
    except ValueError as exc:
        db.rollback();return incident_page(request,db,incident_id=incident_id,error=str(exc),status=409)


# Effective recoveries: administrative endpoints only, never banking instructions.
def recovery_page(request,db,incident_id,*,mode='receive',values=None,review=None,error=None,status=200,recovery_id=None):
    from backend.services.owner_transfer_recovery_service import OwnerTransferRecoveryService
    try:view=OwnerTransferRecoveryService().form(db,incident_id)
    except LookupError as exc:raise HTTPException(404,str(exc)) from None
    except ValueError as exc:raise HTTPException(409,str(exc)) from None
    return templates.TemplateResponse(request=request,name='pages/transfer_recovery.html',context=dict(view=view,mode=mode,values=values or {},review=review,error=error,recovery_id=recovery_id,
        owners=list(db.scalars(select(Owner).order_by(Owner.legal_name))),request_key=str(uuid4())),status_code=status,headers={'Cache-Control':'private, no-store'})


@router.get('/transfer-incidents/{incident_id}/recoveries')
def recovery_history(request:Request,incident_id:int,db=Depends(get_db)):
    return recovery_page(request,db,incident_id)


def recovery_inputs(f):
    result={k:str(f.get(k,'')) for k in ('amount','effective_date','receiving_iban','bank_reference','bank_transaction_id','reason','evidence')}
    return dict(result,received=f.get('received')=='yes',allocations={k[5:]:str(f.get(k,'')) for k in f if k.startswith('fund_')})


@router.post('/transfer-incidents/{incident_id}/recoveries/{action}')
async def recovery_action(request:Request,incident_id:int,action:str,db=Depends(get_db)):
    from backend.services.owner_transfer_recovery_service import OwnerTransferRecoveryService
    f=await request.form();values=recovery_inputs(f);service=OwnerTransferRecoveryService()
    try:
        if action=='preview':return recovery_page(request,db,incident_id,values=values,review=service.preview(db,incident_id,**values))
        if action!='confirm':raise ValueError('Acción no válida.')
        service.confirm(db,incident_id,**values,request_key=str(f.get('request_key','')),expected=str(f.get('expected','')),confirmed=f.get('confirmed')=='yes',operator_id=getattr(request.state,'operator_id',None))
        return RedirectResponse(f'/transfer-incidents/{incident_id}/recoveries',303)
    except LookupError as exc:db.rollback();raise HTTPException(404,str(exc)) from None
    except ValueError as exc:db.rollback();return recovery_page(request,db,incident_id,values=values,error=str(exc),status=409)


@router.get('/transfer-recoveries/{recovery_id}/attribute')
def recovery_attribution_form(request:Request,recovery_id:int,db=Depends(get_db)):
    from backend.models.owner_transfer_recovery import OwnerTransferRecovery
    row=db.get(OwnerTransferRecovery,recovery_id)
    if row is None:raise HTTPException(404)
    return recovery_page(request,db,row.incident_id,mode='attribute',recovery_id=recovery_id)


@router.post('/transfer-recoveries/{recovery_id}/attribute/{action}')
async def recovery_attribution_action(request:Request,recovery_id:int,action:str,db=Depends(get_db)):
    from backend.services.owner_transfer_recovery_service import OwnerTransferRecoveryService
    from backend.models.owner_transfer_recovery import OwnerTransferRecovery
    row=db.get(OwnerTransferRecovery,recovery_id)
    if row is None:raise HTTPException(404)
    iid=row.incident_id;f=await request.form();v=dict(allocations={k[5:]:str(f.get(k,'')) for k in f if k.startswith('fund_')},reason=str(f.get('reason','')));service=OwnerTransferRecoveryService()
    try:
        if action=='preview':return recovery_page(request,db,iid,mode='attribute',recovery_id=recovery_id,values=v,review=service.attribution_preview(db,recovery_id,**v))
        if action!='confirm':raise ValueError('Acción no válida.')
        service.attribute(db,recovery_id,**v,request_key=str(f.get('request_key','')),expected=str(f.get('expected','')),confirmed=f.get('confirmed')=='yes',operator_id=getattr(request.state,'operator_id',None))
        return RedirectResponse(f'/transfer-incidents/{iid}/recoveries',303)
    except ValueError as exc:db.rollback();return recovery_page(request,db,iid,mode='attribute',recovery_id=recovery_id,values=v,error=str(exc),status=409)


@router.post('/transfer-incidents/{incident_id}/recoveries/link/{action}')
async def recovery_link_action(request:Request,incident_id:int,action:str,db=Depends(get_db)):
    from backend.services.owner_transfer_recovery_service import OwnerTransferRecoveryService
    f=await request.form();v=dict(return_id=str(f.get('return_id','')),reason=str(f.get('reason','')));service=OwnerTransferRecoveryService()
    try:
        if action=='preview':return recovery_page(request,db,incident_id,mode='link',values=v,review=service.link_preview(db,incident_id,**v))
        if action!='confirm':raise ValueError('Acción no válida.')
        service.link_return(db,incident_id,**v,request_key=str(f.get('request_key','')),expected=str(f.get('expected','')),confirmed=f.get('confirmed')=='yes',operator_id=getattr(request.state,'operator_id',None))
        return RedirectResponse(f'/transfer-incidents/{incident_id}/recoveries',303)
    except ValueError as exc:db.rollback();return recovery_page(request,db,incident_id,mode='link',values=v,error=str(exc),status=409)


def payout_registration_page(request,db,settlement_id,*,values=None,review=None,error=None,status=200):
    from backend.services.owner_payout_balance_service import OwnerPayoutBalanceService
    s=db.get(OwnerSettlement,settlement_id)
    if s is None:raise HTTPException(404)
    return templates.TemplateResponse(request=request,name='pages/payout_registration_review.html',context=dict(settlement=s,balance=OwnerPayoutBalanceService().summary(db,s),values=values or {},review=review,error=error,request_key=str(uuid4()),
        accounts=list(db.scalars(select(OwnerBankAccount).where(OwnerBankAccount.owner_id==s.owner_id,OwnerBankAccount.active==True,OwnerBankAccount.receives_settlements==True)))),status_code=status,headers={'Cache-Control':'private, no-store'})


@router.get('/settlements/{settlement_id}/payout/review')
def reviewed_payout_form(request:Request,settlement_id:int,db=Depends(get_db)):
    return payout_registration_page(request,db,settlement_id)


@router.post('/settlements/{settlement_id}/payout/{action}')
async def reviewed_payout_action(request:Request,settlement_id:int,action:str,db=Depends(get_db)):
    from backend.services.owner_payout_review_service import OwnerPayoutReviewService
    f=await request.form();v={k:str(f.get(k,'')) for k in ('amount','effective_date','bank_account_id','reference','reason','source_iban','bank_transaction_id','previous_payout_id','previous_bank_id')};v['paid']=f.get('paid')=='yes';service=OwnerPayoutReviewService()
    try:
        if action=='preview':return payout_registration_page(request,db,settlement_id,values=v,review=service.preview(db,settlement_id,**v))
        if action!='confirm':raise ValueError('Acción no válida.')
        service.confirm(db,settlement_id,**v,request_key=str(f.get('request_key','')),expected=str(f.get('expected','')),confirmed=f.get('confirmed')=='yes',operator_id=getattr(request.state,'operator_id',None))
        return RedirectResponse(f'/settlements/{settlement_id}',303)
    except LookupError as exc:db.rollback();raise HTTPException(404,str(exc)) from None
    except ValueError as exc:db.rollback();return payout_registration_page(request,db,settlement_id,values=v,error=str(exc),status=409)


# Loss recognition is informational; never creates banking or settlement entries.
def regularization_page(request,db,incident_id,*,values=None,review=None,error=None,status=200):
    from backend.services.owner_transfer_regularization_service import OwnerTransferRegularizationService
    try:view=OwnerTransferRegularizationService().form(db,incident_id)
    except LookupError as exc:raise HTTPException(404,str(exc)) from None
    except ValueError as exc:raise HTTPException(409,str(exc)) from None
    return templates.TemplateResponse(request=request,name='pages/transfer_regularization.html',context=dict(view=view,values=values or {},review=review,error=error,
        owners=list(db.scalars(select(Owner).order_by(Owner.legal_name))),request_key=str(uuid4())),status_code=status,headers={'Cache-Control':'private, no-store'})

@router.get('/transfer-incidents/{incident_id}/regularizations')
def regularization_history(request:Request,incident_id:int,db=Depends(get_db)):
    return regularization_page(request,db,incident_id)

@router.post('/transfer-incidents/{incident_id}/regularizations/{action}')
async def regularization_action(request:Request,incident_id:int,action:str,db=Depends(get_db)):
    from backend.services.owner_transfer_regularization_service import OwnerTransferRegularizationService
    f=await request.form();v={k:str(f.get(k,'')) for k in ('kind','amount','loss_id','responsible','responsible_owner_id','agreement','reason','evidence','evidence_reference')};v['authorized']=f.get('authorized')=='yes'
    service=OwnerTransferRegularizationService()
    try:
        if action=='preview':return regularization_page(request,db,incident_id,values=v,review=service.preview(db,incident_id,**v))
        if action!='confirm':raise ValueError('Acción no válida.')
        service.confirm(db,incident_id,**v,request_key=str(f.get('request_key','')),expected=str(f.get('expected','')),confirmed=f.get('confirmed')=='yes',operator_id=getattr(request.state,'operator_id',None))
        return RedirectResponse(f'/transfer-incidents/{incident_id}/regularizations',303)
    except LookupError as exc:db.rollback();raise HTTPException(404,str(exc)) from None
    except ValueError as exc:db.rollback();return regularization_page(request,db,incident_id,values=v,error=str(exc),status=409)


def compensation_page(request, db, incident_id, *, values=None, review=None, error=None, status=200):
    from backend.services.owner_loss_compensation_service import OwnerLossCompensationService
    try:view=OwnerLossCompensationService().form(db,incident_id)
    except LookupError as exc:raise HTTPException(404,str(exc)) from None
    except ValueError as exc:raise HTTPException(409,str(exc)) from None
    return templates.TemplateResponse(request=request,name='pages/loss_compensation.html',context=dict(view=view,values=values or {},review=review,error=error,request_key=str(uuid4())),status_code=status,headers={'Cache-Control':'private, no-store'})

@router.get('/transfer-incidents/{incident_id}/compensations')
def compensation_history(request:Request,incident_id:int,db=Depends(get_db)):
    return compensation_page(request,db,incident_id)

@router.get('/settlements/{settlement_id}/compensations')
def settlement_compensation_history(request:Request,settlement_id:int,db=Depends(get_db)):
    from backend.services.owner_loss_compensation_state import compensation_state
    from backend.models.owner_transfer_regularization import OwnerTransferRegularizationOperation
    s=db.get(OwnerSettlement,settlement_id)
    if s is None:raise HTTPException(404)
    state=compensation_state(db,s.owner_id,s.id)
    ids=set(db.scalars(select(OwnerTransferRegularizationOperation.incident_id).where(OwnerTransferRegularizationOperation.responsible_owner_id==s.owner_id)))
    return templates.TemplateResponse(request=request,name='pages/loss_compensation.html',context=dict(view=None,settlement=s,state=state,incident_ids=sorted(ids)),headers={'Cache-Control':'private, no-store'})

@router.post('/transfer-incidents/{incident_id}/compensations/{action}')
async def compensation_action(request:Request,incident_id:int,action:str,db=Depends(get_db)):
    from backend.services.owner_loss_compensation_service import OwnerLossCompensationService
    f=await request.form();v={k:str(f.get(k,'')) for k in ('mode','amount','reason','evidence','loss_id','agreement_reference','authorization_id','settlement_id')}
    v['settlement_ids']=f.getlist('settlement_ids');v['authorized']=f.get('authorized')=='yes'
    service=OwnerLossCompensationService()
    try:
        if action=='preview':return compensation_page(request,db,incident_id,values=v,review=service.preview(db,incident_id,**v))
        if action!='confirm':raise ValueError('Acción no válida.')
        service.confirm(db,incident_id,**v,request_key=str(f.get('request_key','')),expected=str(f.get('expected','')),confirmed=f.get('confirmed')=='yes',operator_id=getattr(request.state,'operator_id',None))
        return RedirectResponse(f'/transfer-incidents/{incident_id}/compensations',303)
    except LookupError as exc:db.rollback();raise HTTPException(404,str(exc)) from None
    except ValueError as exc:db.rollback();return compensation_page(request,db,incident_id,values=v,error=str(exc),status=409)


@router.post('/transfer-incidents/{incident_id}/recovery-adjustments/{action}')
async def recovery_adjustment_action(request: Request, incident_id: int, action: str, db=Depends(get_db)):
    from backend.services.owner_recovery_adjustment_service import OwnerRecoveryAdjustmentService
    form = await request.form()
    values = {key: str(form.get(key, '')) for key in ('recovery_id', 'owner_id', 'loss_id', 'amount', 'authorization_limit', 'reason', 'evidence')}
    values['reversals'] = {key[8:]: str(form[key]) for key in form if key.startswith('reverse_')}
    values['agreement_reviewed'] = form.get('agreement_reviewed') == 'yes'
    service = OwnerRecoveryAdjustmentService()
    try:
        if not values['loss_id']:
            raise ValueError('Seleccione expresamente el destino económico de la recuperación.')
        if action == 'preview':
            return incident_page(request, db, incident_id=incident_id, values=values, recovery_review=service.preview(db, incident_id, **values))
        if action != 'confirm':
            raise ValueError('Acción no válida.')
        service.confirm(db, incident_id, **values, request_key=str(form.get('request_key', '')),
            expected=str(form.get('expected', '')), confirmed=form.get('confirmed') == 'yes', operator_id=getattr(request.state, 'operator_id', None))
        return RedirectResponse(f'/transfer-incidents/{incident_id}#recovery-adjustments', 303)
    except LookupError as exc:
        db.rollback()
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        db.rollback()
        return incident_page(request, db, incident_id=incident_id, values=values, error=str(exc), status=409)

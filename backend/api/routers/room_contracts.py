"""Local-only D3 draft UI. No issue endpoint."""
import json
from fastapi import APIRouter, Depends, Request, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import text
from backend.api.routers.documents import local_only, templates
from backend.database.session import get_db
from backend.services import room_contract_service as service
from backend.services import document_service as library
from backend.services.document_rules import VARIABLES, require
from backend.models.document import DocumentRecord

router = APIRouter(prefix='/room-contracts', dependencies=[Depends(local_only)])


def page(request, db, booking_id, error=None, submitted=None):
    booking, defaults, ctx, choices = service.context(db, booking_id, {k: int(request.query_params[k]) if request.query_params.get(k) else None for k in ('tenant_id','landlord_id','terms_id')})
    if submitted:
        for kind in defaults: defaults[kind].update(submitted[kind])
    return templates.TemplateResponse(request=request, name='pages/room_contract.html', context={'booking': booking, 'defaults': defaults, 'ctx': ctx, 'choices': choices, 'groups': service.groups(db), 'variables': VARIABLES, 'error': error}, headers={'Cache-Control': 'private, no-store'})


def form_config(form, groups):
    result = {'values': {key: form.get('value.' + key) or None for key in VARIABLES if 'value.' + key in form}, 'selection': {key: form.get('variant.' + key) if form.get('include.' + key) == 'on' else False for key in groups}}
    if 'monthly_clause' in form:
        choice = form.get('monthly_clause')
        require(choice in ('', 'c08', 'c09') and (not choice or groups.get(choice)), 'Cláusula mensual no disponible.')
        for key in ('c08', 'c09'):
            if key in groups:
                result['selection'][key] = groups[key][0].variant if choice == key else False
    return result


@router.get('/booking/{booking_id}')
def compose(request: Request, booking_id: int, db=Depends(get_db)):
    try: return page(request, db, booking_id)
    except ValueError as exc: raise HTTPException(404, str(exc))


@router.post('/booking/{booking_id}')
async def preview(request: Request, booking_id: int, db=Depends(get_db)):
    form = await request.form(); submitted = None
    try:
        db.execute(text('BEGIN IMMEDIATE'))
        require(form.get('reviewed') == 'on', 'Confirme la revisión del borrador.')
        submitted = form_config(form, service.groups(db))
        parties = {k: int(form[k]) if form.get(k) else None for k in ('tenant_id', 'landlord_id', 'terms_id')}
        row = service.compose(db, booking_id, submitted, parties)
        db.commit()
        return RedirectResponse('/room-contracts/preview/' + row.id, 303)
    except (ValueError, OSError) as exc:
        db.rollback()
        return page(request, db, booking_id, str(exc) if isinstance(exc, ValueError) else 'No se pudo guardar el borrador.', submitted)


@router.post('/booking/{booking_id}/defaults')
async def defaults(request: Request, booking_id: int, db=Depends(get_db)):
    form = await request.form()
    try:
        _, _, ctx, _ = service.context(db, booking_id)
        scope = str(form.get('scope'))
        require(scope in ('general', 'property', 'room'), 'Nivel no válido.')
        payload = form_config(form, service.groups(db))
        # Never persist personal reservation facts into reusable profiles.
        payload['values'] = {k: v for k, v in payload['values'].items() if k.startswith(('payment.', 'conditions.'))}
        library.save_defaults(db, service.FAMILY, scope, {'general': 0, 'property': ctx['property_id'], 'room': ctx['room_id']}[scope], payload)
        db.commit()
        return RedirectResponse(f'/room-contracts/booking/{booking_id}', 303)
    except ValueError as exc:
        db.rollback(); return page(request, db, booking_id, str(exc))


@router.get('/preview/{record_id}')
def result(request: Request, record_id: str, db=Depends(get_db)):
    row = db.get(DocumentRecord, record_id)
    if not row or not json.loads(row.snapshot).get('d3_draft'): raise HTTPException(404)
    return templates.TemplateResponse(request=request, name='pages/room_contract_preview.html', context={'item': row, 'snapshot': json.loads(row.snapshot)}, headers={'Cache-Control': 'private, no-store'})

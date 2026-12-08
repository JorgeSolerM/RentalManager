"""Minimal local-only documentary UI; all state changes go through admin CSRF."""
import json
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from backend.database.session import get_db
from backend.models.document import DocumentVersion, DocumentDefault, DocumentRecord
from backend.services import document_service as service
from backend.services.document_rules import VARIABLES, require


def local_only(request: Request):
    # Fail closed even if this router is accidentally mounted without middleware.
    if getattr(request.state, 'admin_remote', None) is not False or not getattr(request.state, 'admin_csrf', None):
        raise HTTPException(403, 'Documentos disponibles únicamente en administración local.')


router = APIRouter(prefix='/documents', dependencies=[Depends(local_only)])
templates = Jinja2Templates(directory='backend/templates')
templates.env.filters['from_json'] = json.loads
templates.env.filters['document_state'] = lambda value: {'draft': 'borrador', 'approved': 'aprobada', 'retired': 'retirada', 'preview': 'vista previa', 'issued': 'emitido'}.get(value, value)


def page(request, db, mode, **context):
    return templates.TemplateResponse(request=request, name='pages/documents.html', context={
        'mode': mode, 'variables': VARIABLES, 'versions': service.versions(db),
        'error': None, 'values': {}, **context}, headers={'Cache-Control': 'private, no-store'})


def integer(form, name):
    raw = form.get(name, '')
    return int(raw) if raw else None


@router.get('')
def listing(request: Request, db=Depends(get_db)):
    return page(request, db, 'library', records=list(db.scalars(select(DocumentRecord).order_by(DocumentRecord.created_at.desc()).limit(50))))


@router.get('/versions/new')
def new_version(request: Request, kind: str = 'clause', copy: int | None = None, db=Depends(get_db)):
    item = db.get(DocumentVersion, copy) if copy else None
    if kind not in ('clause', 'family'):
        raise HTTPException(400, 'Tipo no válido.')
    return page(request, db, 'version_form', item=item, kind=item.kind if item else kind)


@router.post('/versions/new')
async def create_version(request: Request, db=Depends(get_db)):
    form = await request.form()
    try:
        kind = str(form.get('kind'))
        if kind == 'clause':
            blocks = json.loads(form['blocks']) if form.get('blocks', '').strip() else [{'type': 'paragraph', 'text': p} for p in str(form.get('body', '')).split('\n\n') if p.strip()]
            payload = {'blocks': blocks, 'requires': str(form.get('requires', '')).split(), 'excludes': str(form.get('excludes', '')).split()}
        else:
            slots = []
            keys = sorted({v.key for v in service.versions(db, 'clause')})
            for name in keys:
                if form.get('include.' + name) == 'on':
                    slots.append({'key': name, 'required': form.get('required.' + name) == 'on', 'annex': form.get('annex.' + name) == 'on', 'order': int(form.get('order.' + name, 0)), 'default': str(form['default.' + name]) if form.get('default.' + name) else False})
            payload = {'slots': slots, 'required_variables': form.getlist('required_variable'), 'synthetic': True}
            upload = form.get('master')
            if upload and getattr(upload, 'filename', ''):
                payload['master_hash'] = service.save_master(db, await upload.read(5_000_001))
            elif form.get('master_hash'):
                payload['master_hash'] = str(form['master_hash'])
        row = service.save_version(db, kind=kind, name=str(form.get('key', '')), variant=str(form.get('variant', 'standard')), language=str(form.get('language', 'es')), title=str(form.get('title', '')), category=str(form.get('category', 'general')), source_id=integer(form, 'source_id'), payload=payload)
        db.commit()
        return RedirectResponse(f'/documents/versions/{row.id}', 303)
    except (ValueError, KeyError, TypeError, IntegrityError):
        db.rollback()
        return page(request, db, 'version_form', kind=form.get('kind', 'clause'), item=None, values=dict(form), error='No se ha guardado. Revise identificadores, bloques, reglas y archivos; una edición simultánea requiere recargar.')


@router.get('/versions/{version_id}')
def detail(request: Request, version_id: int, db=Depends(get_db)):
    item = db.get(DocumentVersion, version_id)
    if item is None:
        raise HTTPException(404)
    return page(request, db, 'version', item=item, payload=json.dumps(json.loads(item.payload), ensure_ascii=False, indent=2))


@router.post('/versions/{version_id}/state')
async def state(request: Request, version_id: int, db=Depends(get_db)):
    try:
        service.transition(db, db.get(DocumentVersion, version_id), str((await request.form()).get('action')))
        db.commit()
    except (ValueError, IntegrityError):
        db.rollback(); raise HTTPException(409, 'Transición no permitida.')
    return RedirectResponse(f'/documents/versions/{version_id}', 303)


@router.get('/defaults')
def defaults(request: Request, db=Depends(get_db)):
    return page(request, db, 'defaults', profiles=list(db.scalars(select(DocumentDefault).order_by(DocumentDefault.id.desc()).limit(50))))


@router.post('/defaults')
async def set_defaults(request: Request, db=Depends(get_db)):
    form = await request.form()
    try:
        service.save_defaults(db, str(form['family']), str(form['scope']), int(form['target']), json.loads(form['payload']))
        db.commit()
    except (ValueError, KeyError, IntegrityError):
        db.rollback()
        return page(request, db, 'defaults', profiles=[], error='Predeterminados no válidos; no se han guardado.')
    return RedirectResponse('/documents/defaults', 303)


@router.get('/compose/{family_id}')
def compose(request: Request, family_id: int, booking_id: int | None = None, db=Depends(get_db)):
    family = db.get(DocumentVersion, family_id)
    if not family or family.kind != 'family':
        raise HTTPException(404)
    return page(request, db, 'compose', family=family, spec=json.loads(family.payload), booking_id=booking_id)


@router.post('/compose/{family_id}')
async def make_preview(request: Request, family_id: int, db=Depends(get_db)):
    form = await request.form(); row = None
    try:
        require(form.get('reviewed') == 'on', 'Confirme revisión de datos sintéticos.')
        family = db.get(DocumentVersion, family_id)
        require(family and family.kind == 'family', 'Familia no encontrada.')
        final = {'values': {}, 'selection': {}}
        for name in VARIABLES:
            if form.get('clear.' + name) == 'on':
                final['values'][name] = None
            elif form.get('value.' + name, '') != '':
                final['values'][name] = form['value.' + name]
        for slot in json.loads(family.payload)['slots']:
            name = slot['key']; choice = form.get('choice.' + name, '')
            if form.get('exclude.' + name) == 'on':
                final['selection'][name] = False
            elif choice:
                final['selection'][name] = choice
        row = service.preview(db, family_id, final, **{k: integer(form, k) for k in ('booking_id', 'tenant_id', 'landlord_id', 'terms_id')})
        db.commit()
        return RedirectResponse(f'/documents/records/{row.id}', 303)
    except (ValueError, IntegrityError, OSError) as exc:
        db.rollback()
        if row:
            service.private_file(db, row.id + '.docx').unlink(missing_ok=True)
        family = db.get(DocumentVersion, family_id)
        if not family:
            raise HTTPException(404)
        message = str(exc) if isinstance(exc, ValueError) else 'No se pudo preparar el documento; no se ha emitido.'
        return page(request, db, 'compose', family=family, spec=json.loads(family.payload), booking_id=None, error=message)


@router.get('/records/{record_id}')
def record(request: Request, record_id: str, db=Depends(get_db)):
    row = db.get(DocumentRecord, record_id)
    if row is None:
        raise HTTPException(404)
    return page(request, db, 'record', item=row, snapshot=json.loads(row.snapshot))


@router.post('/records/{record_id}/issue')
async def issue(request: Request, record_id: str, db=Depends(get_db)):
    form = await request.form()
    try:
        require(form.get('confirmed') == 'on', 'Revise la vista previa.')
        service.issue(db, db.get(DocumentRecord, record_id)); db.commit()
    except (ValueError, IntegrityError, OSError):
        db.rollback(); raise HTTPException(409, 'No se puede confirmar esta vista previa.')
    return RedirectResponse(f'/documents/records/{record_id}', 303)


@router.get('/records/{record_id}/download')
def download(request: Request, record_id: str, db=Depends(get_db)):
    try:
        raw = service.download(db, db.get(DocumentRecord, record_id))
    except (ValueError, OSError):
        raise HTTPException(404, 'Archivo no disponible.')
    return Response(raw, media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document', headers={
        'Content-Disposition': 'attachment; filename="RentalManager-ejemplo-sintetico.docx"', 'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})

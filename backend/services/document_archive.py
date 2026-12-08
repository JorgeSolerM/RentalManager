"""Only documentary writes. Immutable originals and explicitly linked revisions."""
import hashlib,json,re
from datetime import date
from uuid import UUID,uuid4
from sqlalchemy import select
from backend.models.document_archive import DocumentAttachment
from backend.models.document import DocumentRecord
from backend.models.booking import Booking
from backend.models.person import Person
from backend.services import document_service as library, document_pdf
from backend.services.document_rules import require, canonical
from backend.services.document_docx import validate_docx

CATEGORIES = {'contract':'Contrato existente','extension':'Ampliación de contrato','amendment':'Modificación de condiciones','termination':'Rescisión','key_handover':'Entrega de llaves','key_return':'Devolución de llaves','inventory':'Inventario','annex':'Anexo'}
from backend.services.document_catalog import D6
CATEGORIES.update({k:v[0] for k,v in D6.items()})

STATES = {'draft':'Borrador','issued':'Emitido / aportado','signed':'Firmado declarado'}

def context(db, booking_id=None, tenant_id=None):
    require(booking_id or tenant_id, 'Seleccione reserva o inquilino.')
    booking = db.get(Booking, booking_id) if booking_id else None
    person = db.get(Person, tenant_id) if tenant_id else None
    require(not booking_id or booking, 'Reserva inexistente.')
    require(not tenant_id or person, 'Inquilino inexistente.')
    require(not (booking and person) or any(p.person_id == tenant_id and p.role == 'tenant' for p in booking.parties), 'Inquilino ajeno a la reserva.')
    return booking, person

def file_path(db, identifier, extension):
    require(str(UUID(identifier)) == identifier and extension in ('docx','pdf'), 'Identificador no válido.')
    root = library.private_root(db); path = root/(identifier+'.'+extension)
    require(not path.is_symlink() and path.resolve().parent == root.resolve(), 'Ruta privada no válida.')
    return path

def save(db, raw, *, filename, title, category, state='draft', booking_id=None, tenant_id=None, record_id=None, parent_id=None, signed_on=None, confirmed=False, details=None):
    booking,_ = context(db, booking_id, tenant_id)
    if booking and not tenant_id:
        tenants=[p.person_id for p in booking.parties if p.role=='tenant']
        if len(tenants)==1:tenant_id=tenants[0]
    require(isinstance(title,str) and 1 <= len(title.strip()) <= 180, 'Título requerido (máximo 180).')
    require(not re.search(r'[\x00-\x1f]',title), 'Título no válido.')
    require(category in CATEGORIES and state in STATES, 'Clasificación o estado no válido.')
    require(re.fullmatch(r'[^/\\:\x00-\x1f]{1,200}\.(docx|pdf)', filename, re.I), 'Nombre de archivo no válido; solo DOCX o PDF.')
    extension = filename.rsplit('.',1)[1].lower()
    if extension=='docx':validate_docx(raw,template=False)
    else:document_pdf.validate_pdf(raw)
    if state == 'signed':
        require(confirmed and signed_on, 'Confirme expresamente la firma y su fecha; no se verifica criptográficamente.')
        require(date.fromisoformat(signed_on).isoformat() == signed_on, 'Fecha de firma no válida.')
    else: require(not signed_on, 'La fecha de firma requiere estado firmado.')
    if record_id:
        record = db.get(DocumentRecord, record_id)
        require(record is not None, 'Documento generado inexistente.')
        if not booking_id and tenant_id:
            require(json.loads(record.snapshot).get('context',{}).get('tenant_id')==tenant_id, 'Documento ajeno al inquilino.')
            booking_id=record.booking_id
        require(record.booking_id == booking_id, 'Documento generado ajeno a la reserva.')
        source_tenant = json.loads(record.snapshot).get('context',{}).get('tenant_id')
        require(not tenant_id or source_tenant == tenant_id, 'Documento generado ajeno al inquilino.')
        tenant_id=source_tenant
        context(db,booking_id,tenant_id)
    if parent_id:
        parent = db.get(DocumentAttachment, parent_id)
        require(parent and (parent.booking_id,parent.tenant_id,parent.record_id)==(booking_id,tenant_id,record_id), 'Versión anterior ajena al documento.')
    row=DocumentAttachment(id=str(uuid4()),booking_id=booking_id,tenant_id=tenant_id,record_id=record_id,parent_id=parent_id,title=title.strip(),category=category,state=state,format=extension,sha256=hashlib.sha256(raw).hexdigest(),signed_on=signed_on,details=canonical(details or {}))
    path=file_path(db,row.id,extension)
    with path.open('xb') as stream:stream.write(raw)
    db.info.setdefault('document_pending_files',[]).append(path)
    db.add(row);db.flush();return row

def download(db,row):
    require(row is not None, 'Archivo no encontrado.')
    raw=file_path(db,row.id,row.format).read_bytes()
    require(hashlib.sha256(raw).hexdigest()==row.sha256, 'Integridad documental incorrecta.')
    return raw

def pdf(db,record_id):
    record=db.get(DocumentRecord,record_id);require(record is not None,'Documento no encontrado.')
    existing=db.scalar(select(DocumentAttachment).where(DocumentAttachment.record_id==record.id,DocumentAttachment.format=='pdf',DocumentAttachment.state=='draft'))
    if existing and json.loads(existing.details).get('conversion'):
        download(db,existing);return existing
    raw=library.download(db,record)
    converted=document_pdf.convert(raw,library.private_root(db))
    return save(db,converted,filename='conversion.pdf',title='PDF del borrador generado',category=json.loads(record.snapshot).get('category','contract'),booking_id=record.booking_id,tenant_id=json.loads(record.snapshot).get('context',{}).get('tenant_id'),record_id=record.id,details={'conversion':'LibreOffice local','source_sha256':record.sha256})

def listing(db,booking_id=None,tenant_id=None):
    context(db,booking_id,tenant_id)
    query=select(DocumentAttachment)
    if booking_id:query=query.where(DocumentAttachment.booking_id==booking_id)
    if tenant_id:query=query.where(DocumentAttachment.tenant_id==tenant_id)
    attachments=list(db.scalars(query.order_by(DocumentAttachment.created_at.desc(),DocumentAttachment.id)))
    records=select(DocumentRecord)
    if booking_id:records=records.where(DocumentRecord.booking_id==booking_id)
    generated=list(db.scalars(records.order_by(DocumentRecord.created_at.desc())))
    if tenant_id:generated=[r for r in generated if json.loads(r.snapshot).get('context',{}).get('tenant_id')==tenant_id]
    return generated,attachments

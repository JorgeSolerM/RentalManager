"""Local document workflow. Reads agreed terms; never posts financial operations."""
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4
from sqlalchemy import select, func, update, event
from sqlalchemy.orm import Session
from backend.models.document import DocumentVersion, DocumentDefault, DocumentRecord, DocumentUse
from backend.services.document_rules import canonical, config, key, require, validate_payload, text_tokens
from backend.services.document_docx import render, validate_docx


@event.listens_for(Session, 'after_rollback')
def discard_uncommitted_documents(session):
    for path in session.info.pop('document_pending_files', []):
        path.unlink(missing_ok=True)


@event.listens_for(Session, 'after_commit')
def keep_committed_documents(session):
    session.info.pop('document_pending_files', None)


def private_root(db):
    database = db.get_bind().engine.url.database
    require(database and database != ':memory:', 'Se requiere una base documental en archivo.')
    root = Path(database).resolve().parent / 'documents-private'
    require(not root.is_symlink() and root.resolve().parent == Path(database).resolve().parent, 'Almacén privado no válido.')
    root.mkdir(exist_ok=True)
    return root


def private_file(db, filename):
    require(re.fullmatch(r'[a-z0-9-]+\.docx', filename), 'Nombre de archivo no válido.')
    root = private_root(db); path = root / filename
    require(not path.is_symlink() and path.resolve().parent == root.resolve(), 'Ruta privada no válida.')
    return path


def master_bytes(db, payload):
    digest = payload.get('master_hash')
    if not digest:
        return (Path(__file__).resolve().parents[1] / 'document_templates/synthetic.docx').read_bytes()
    require(re.fullmatch('[a-f0-9]{64}', digest), 'Maestra no válida.')
    raw = private_file(db, 'master-' + digest + '.docx').read_bytes()
    require(hashlib.sha256(raw).hexdigest() == digest, 'Integridad de maestra incorrecta.')
    return raw


def save_master(db, raw):
    validate_docx(raw)
    digest = hashlib.sha256(raw).hexdigest(); path = private_file(db, 'master-' + digest + '.docx')
    try:
        with path.open('xb') as f:
            f.write(raw)
    except FileExistsError:
        require(hashlib.sha256(path.read_bytes()).hexdigest() == digest, 'Integridad de maestra incorrecta.')
    return digest


def versions(db, kind=None):
    query = select(DocumentVersion)
    if kind:
        query = query.where(DocumentVersion.kind == kind)
    return list(db.scalars(query.order_by(DocumentVersion.key, DocumentVersion.variant, DocumentVersion.language, DocumentVersion.version.desc())))


def save_version(db, *, kind, name, variant, language, title, category, payload, source_id=None):
    key(name); key(variant); key(category)
    require(re.fullmatch(r'[a-z]{2}(?:-[A-Z]{2})?', language), 'Idioma no válido.')
    require(isinstance(title, str) and 1 <= len(title.strip()) <= 180 and '{{' not in title, 'Título no válido.')
    text_tokens(title)
    previous = db.scalar(select(DocumentVersion).where(DocumentVersion.kind == kind, DocumentVersion.key == name, DocumentVersion.variant == variant, DocumentVersion.language == language).order_by(DocumentVersion.version.desc()))
    if previous and previous.category in ('d3_review','d4_review','d6_review'):
        category = previous.category
        payload = dict(payload)
        if kind == 'clause':
            payload['provenance'] = json.loads(previous.payload).get('provenance', {})
    validate_payload(kind, payload)
    if kind == 'family':
        # Pin the complete master bytes to this family version, including the
        # bundled example; a later software update must not change its layout.
        payload = dict(payload)
        payload['master_hash'] = save_master(db, master_bytes(db, payload))
    if source_id:
        source = db.get(DocumentVersion, source_id)
        require(source and source.kind == kind and source.key == name and source.variant == variant and source.language != language and source.status == 'approved', 'Versión fuente de traducción no válida.')
    number = (db.scalar(select(func.max(DocumentVersion.version)).where(DocumentVersion.kind == kind, DocumentVersion.key == name, DocumentVersion.variant == variant, DocumentVersion.language == language)) or 0) + 1
    row = DocumentVersion(kind=kind, key=name, variant=variant, language=language, version=number, title=title.strip(), category=category, payload=canonical(payload), source_id=source_id)
    db.add(row); db.flush()
    return row


def transition(db, row, action):
    require(row is not None, 'Versión no encontrada.')
    if action == 'approve':
        require(row.category not in ('d3_review','d4_review','d6_review'), 'D3 pendiente de aprobación; activación real bloqueada.')
        require(row.status == 'draft', 'Solo se aprueba un borrador.')
        validate_payload(row.kind, json.loads(row.payload))
        row.status = 'approved'
    elif action == 'retire':
        require(row.status in ('draft', 'approved'), 'Versión ya retirada.')
        row.status = 'retired'; row.active = False
    elif action in ('activate', 'deactivate'):
        require(row.status != 'retired', 'Una versión retirada no se reactiva.')
        row.active = action == 'activate'
    else:
        raise ValueError('Acción no válida.')
    db.flush()


def save_defaults(db, family, scope, target, payload):
    key(family)
    require(scope in ('general', 'property', 'room') and type(target) is int and ((scope == 'general' and target == 0) or (scope != 'general' and target > 0)), 'Nivel no válido.')
    if scope != 'general':
        from backend.models.property import Property
        from backend.models.room import Room
        require(db.get(Property if scope == 'property' else Room, target) is not None, 'Destino inexistente.')
    row = DocumentDefault(family=family, scope=scope, target=target, payload=canonical(config(payload)))
    db.add(row); db.flush(); return row


def source_values(db, booking_id, tenant_id=None, landlord_id=None, terms_id=None):
    """Only explicit parties and confirmed terms. No payment/custody queries."""
    if not booking_id:
        require(not any((tenant_id, landlord_id, terms_id)), 'Se requiere reserva para vincular datos.')
        return {}, {}
    from backend.models.booking import Booking
    from backend.models.person import Person
    from backend.models.owner import Owner
    from backend.models.booking_financial_terms import BookingFinancialTerms
    from backend.core.property_address import format_property_address
    booking = db.get(Booking, booking_id)
    require(booking is not None, 'Reserva no encontrada.')
    room, prop = booking.room, booking.room.property
    values = {'booking.origin': booking.origin, 'booking.start': booking.check_in.isoformat(), 'booking.end': booking.check_out.isoformat(), 'room.code': room.code}
    # Reuse the canonical formatter. The reviewer must complete missing details;
    # never fall back to stale legacy text when structured street data exists.
    address = format_property_address(prop) if prop.street else prop.address
    if address:
        values['property.address'] = address
    if tenant_id:
        require(any(p.person_id == tenant_id and p.role == 'tenant' for p in booking.parties), 'Inquilino no vinculado a la reserva.')
        person = db.get(Person, tenant_id)
        values.update({'tenant.name': person.full_name, 'tenant.document': person.document_number, 'tenant.address': person.address_line, 'tenant.email': person.email})
    if landlord_id:
        require(any(o.owner_id == landlord_id for o in prop.ownerships), 'Propietario no vinculado al inmueble.')
        owner = db.get(Owner, landlord_id)
        values.update({'landlord.name': owner.legal_name, 'landlord.document': owner.tax_id})
        # Membership is not legal authority: final UI requires explicit review.
    if terms_id:
        terms = db.get(BookingFinancialTerms, terms_id)
        require(terms and terms.booking_id == booking_id and terms.status == 'confirmed', 'Seleccione condiciones pactadas confirmadas de esta reserva.')
        values.update({'terms.rent': str(terms.monthly_rent), 'terms.deposit': str(terms.deposit_agreed), 'terms.currency': terms.currency, 'payment.day': terms.usual_due_day})
    return values, {'booking_id': booking_id, 'property_id': prop.id, 'room_id': room.id, 'tenant_id': tenant_id, 'landlord_id': landlord_id, 'terms_id': terms_id}


def resolve(db, family, final, source=None, context=None, *, review=False):
    context = context or {}; spec = json.loads(family.payload)
    values = {}; selection = {}; provenance = {}
    for scope, target in [('general', 0), ('property', context.get('property_id')), ('room', context.get('room_id'))]:
        if target is None:
            continue
        profile = db.scalar(select(DocumentDefault).where(DocumentDefault.family == family.key, DocumentDefault.scope == scope, DocumentDefault.target == target).order_by(DocumentDefault.id.desc()).limit(1))
        if profile:
            data = config(json.loads(profile.payload))
            for kind, into in [('values', values), ('selection', selection)]:
                into.update(data[kind]); provenance.update({kind + '.' + n: f'{scope}:{profile.id}' for n in data[kind]})
    # Facts from the selected reservation are more specific than property defaults.
    data = config({'values': source or {}})
    values.update(data['values']); provenance.update({'values.' + n: 'reserva revisable' for n in data['values']})
    data = config(final)
    values.update(data['values']); selection.update(data['selection'])
    provenance.update({'values.' + n: 'selección final' for n in data['values']})
    provenance.update({'selection.' + n: 'selección final' for n in data['selection']})
    slots = sorted(spec['slots'], key=lambda x: (x.get('annex', False), x['order']))
    require(not set(selection) - {s['key'] for s in slots}, 'Cláusula fuera de la familia.')
    clauses = []
    for slot in slots:
        choice = selection.get(slot['key'], slot.get('default', False))
        require(choice is not False or not slot['required'], 'Cláusula obligatoria: ' + slot['key'])
        if choice is False:
            continue
        row = db.scalar(select(DocumentVersion).where(DocumentVersion.kind == 'clause', DocumentVersion.key == slot['key'], DocumentVersion.variant == choice, DocumentVersion.language == family.language, (DocumentVersion.status.in_(['draft','approved','retired']) if review else DocumentVersion.status.in_(['approved','retired']))).order_by(DocumentVersion.version.desc()).limit(1))
        require(row is not None and row.active and row.status != 'retired', 'No hay variante activa disponible: ' + slot['key'])
        require(not review or row.category in ('d3_review','d4_review','d6_review'), 'Texto sin procedencia de revisión.')
        clauses.append({'id': row.id, 'key': row.key, 'variant': row.variant, 'version': row.version, 'language': row.language, 'title': row.title, 'annex': slot.get('annex', False), 'payload': json.loads(row.payload)})
    chosen = {c['key']: c for c in clauses}
    def matches(rule):
        parts = rule.split(':'); found = chosen.get(parts[0])
        return bool(found and (len(parts) == 1 or found['variant'] == parts[1]))
    graph = {}
    for clause in clauses:
        require(all(matches(r) for r in clause['payload'].get('requires', [])), 'Dependencia ausente: ' + clause['key'])
        require(not any(matches(r) for r in clause['payload'].get('excludes', [])), 'Incompatibilidad: ' + clause['key'])
        graph[clause['key']] = [r.split(':')[0] for r in clause['payload'].get('requires', [])]
    visited = set()
    def visit(name, stack):
        require(name not in stack, 'Ciclo de dependencias.')
        if name in visited:
            return
        for nxt in graph.get(name, []):
            visit(nxt, stack | {name})
        visited.add(name)
    for name in graph:
        visit(name, set())
    for name in spec.get('required_variables', []):
        require(values.get(name) is not None, 'Falta variable obligatoria: ' + name)
    if values.get('booking.start') and values.get('booking.end'):
        require(values['booking.start'] < values['booking.end'], 'Intervalo de fechas no válido.')
    if values.get('conditions.utilities') == 'limited':
        require(values.get('conditions.utilities_limit') is not None, 'Falta el límite de suministros.')
    return clauses, values, provenance


def preview(db, family_id, final, *, booking_id=None, tenant_id=None, landlord_id=None, terms_id=None):
    family = db.get(DocumentVersion, family_id)
    require(family and family.kind == 'family' and family.status == 'approved' and family.active, 'Familia no aprobada o inactiva.')
    spec = validate_payload('family', json.loads(family.payload))
    source, context = source_values(db, booking_id, tenant_id, landlord_id, terms_id)
    clauses, values, provenance = resolve(db, family, final, source, context)
    master = master_bytes(db, spec)
    raw, resolved = render(master, clauses, values)
    record_id = str(uuid4()); path = private_file(db, record_id + '.docx')
    digest = hashlib.sha256(raw).hexdigest()
    snapshot = {'synthetic': True, 'family': {'id': family.id, 'key': family.key, 'version': family.version, 'payload': spec}, 'clauses': clauses, 'resolved': resolved, 'values': values, 'provenance': provenance, 'context': context, 'actor': 'administración local', 'master_sha256': hashlib.sha256(master).hexdigest()}
    row = DocumentRecord(id=record_id, family_id=family.id, booking_id=booking_id, snapshot=canonical(snapshot), sha256=digest)
    try:
        with path.open('xb') as stream:
            stream.write(raw)
        db.info.setdefault('document_pending_files', []).append(path)
        db.add(row); db.flush()
        for version_id in {family.id, *(c['id'] for c in clauses)}:
            db.add(DocumentUse(record_id=row.id, version_id=version_id))
        db.flush()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return row


def download(db, record):
    require(record is not None, 'Documento no encontrado.')
    require(str(UUID(record.id)) == record.id, 'Identificador no válido.')
    raw = private_file(db, record.id + '.docx').read_bytes()
    require(hashlib.sha256(raw).hexdigest() == record.sha256, 'Integridad documental incorrecta.')
    return raw


def issue(db, record):
    require(record is not None, 'Documento no encontrado.')
    require(not (json.loads(record.snapshot).get('d3_draft') or json.loads(record.snapshot).get('d4_draft') or json.loads(record.snapshot).get('d6_draft')), 'Emisión real deshabilitada.')
    if record.status == 'issued':
        return record
    used = list(db.scalars(select(DocumentVersion).join(DocumentUse, DocumentUse.version_id == DocumentVersion.id).where(DocumentUse.record_id == record.id)))
    require(used and all(v.status == 'approved' and v.active for v in used), 'La selección ya no está aprobada; prepare otra vista previa.')
    download(db, record)
    # Compare-and-set: concurrent confirmation of the same preview is one emission.
    db.execute(update(DocumentRecord).where(DocumentRecord.id == record.id, DocumentRecord.status == 'preview').values(
        status='issued', issued_at=datetime.now(timezone.utc).replace(tzinfo=None)), execution_options={'synchronize_session': False})
    db.flush(); db.refresh(record)
    require(record.status == 'issued', 'No se pudo confirmar la emisión.')
    return record

"""D3 isolated draft composition. No legal approval or financial writes."""
import hashlib
import json
from uuid import uuid4
from sqlalchemy import select, func
from backend.models.booking import Booking
from backend.models.document import DocumentVersion, DocumentDefault, DocumentRecord, DocumentUse
from backend.services import document_service as library
from backend.services.document_rules import config, require, canonical, VARIABLES
from backend.services.document_docx import render

FAMILY = 'room_contract_d3'


def family(db):
    row = db.scalar(select(DocumentVersion).where(DocumentVersion.kind == 'family', DocumentVersion.key == FAMILY).order_by(DocumentVersion.version.desc()))
    require(row is not None and row.active and row.status == 'draft', 'Familia contractual ausente, inactiva o retirada.')
    return row


def groups(db):
    result = {}
    seen = set()
    for row in library.versions(db, 'clause'):
        identity = (row.key, row.variant, row.language)
        if identity in seen: continue
        seen.add(identity)
        if row.category != 'd3_review' or row.status == 'retired' or not row.active or row.language != 'es':
            continue
        variants = result.setdefault(row.key, [])
        if not any(v.variant == row.variant for v in variants):
            variants.append(row)
    return result


def context(db, booking_id, parties=None):
    booking = db.get(Booking, booking_id)
    require(booking is not None, 'Reserva no encontrada.')
    tenants = [p.person_id for p in booking.parties if p.role == 'tenant']
    owners = [p.owner_id for p in booking.room.property.ownerships]
    terms = [t.id for t in booking.financial_terms if t.status == 'confirmed']
    choices = {'tenant_id': tenants, 'landlord_id': owners, 'terms_id': terms}
    chosen = {}
    for key, ids in choices.items():
        requested = (parties or {}).get(key)
        chosen[key] = requested or (ids[0] if len(ids) == 1 else None)
        require(not chosen[key] or chosen[key] in ids, 'Selección no vinculada a esta reserva.')
    values, ctx = library.source_values(db, booking_id, **chosen)
    defaults = {'values': {}, 'selection': {}}
    for scope, target in [('general', 0), ('property', ctx['property_id']), ('room', ctx['room_id'])]:
        row = db.scalar(select(DocumentDefault).where(DocumentDefault.family == FAMILY, DocumentDefault.scope == scope, DocumentDefault.target == target).order_by(DocumentDefault.id.desc()))
        if row:
            payload = config(json.loads(row.payload))
            for kind in defaults: defaults[kind].update(payload[kind])
    defaults['values'].update({k: v for k, v in values.items() if v is not None})
    defaults = config(defaults)
    return booking, defaults, ctx, choices


def compose(db, booking_id, final, parties=None):
    booking, effective, ctx, choices = context(db, booking_id, parties)
    final = config(final)
    for kind in effective: effective[kind].update(final[kind])
    values, selection = effective['values'], effective['selection']
    for name in ('tenant.name', 'booking.start', 'booking.end', 'room.code', 'property.address'):
        require(values.get(name), 'Complete el dato: ' + VARIABLES[name][0])
    require(values['booking.start'] < values['booking.end'], 'Intervalo de fechas no válido.')
    available = groups(db)
    require(not set(selection) - set(available), 'Grupo de cláusula desconocido.')
    require(not (selection.get('c08') and selection.get('c09')), 'Transferencia y giro de recibos son alternativas excluyentes.')
    for name in ('payment.initial', 'payment.monthly', 'payment.deposit'):
        require(values.get(name) not in ('housinganywhere', 'flatio', 'spotahome', 'other'), 'Modalidad contractual sin texto confirmado: ' + VARIABLES[name][0])
    require(not values.get('payment.initial'), 'Texto de pago inicial pendiente de confirmar.')
    require(values.get('payment.monthly') in (None, 'transfer', 'direct_debit'), 'Modalidad mensual no confirmada.')
    require(values.get('payment.deposit') in (None, 'transfer'), 'Modalidad de fianza no confirmada.')
    if values.get('payment.monthly') == 'transfer': require(selection.get('c08') and not selection.get('c09'), 'Seleccione la cláusula de transferencia.')
    if values.get('payment.monthly') == 'direct_debit': require(selection.get('c09') and not selection.get('c08'), 'Seleccione la cláusula de giro de recibos.')
    if values.get('payment.deposit'): require(selection.get('c11'), 'Seleccione el texto de constitución de fianza.')
    if values.get('conditions.registration'): require(selection.get('c06'), 'Seleccione el texto localizado de empadronamiento.')
    require(not (values.get('conditions.registration') is False and selection.get('c06')), 'Desmarque la cláusula de empadronamiento para omitirla.')
    clauses = []
    for key, variants in sorted(available.items()):
        variant = selection.get(key, False)
        if not variant: continue
        row = next((r for r in variants if r.variant == variant), None)
        require(row is not None, 'Variante sin contenido confirmado: ' + key)
        clauses.append({'id': row.id, 'key': row.key, 'variant': row.variant, 'version': row.version, 'title': row.title, 'language': row.language, 'annex': False, 'payload': json.loads(row.payload)})
    require(clauses, 'Seleccione al menos una cláusula localizada.')
    selected = {c['key']: c for c in clauses}
    for clause in clauses:
        def matches(rule):
            key, _, variant = rule.partition(':')
            return key in selected and (not variant or selected[key]['variant'] == variant)
        require(all(matches(r) for r in clause['payload'].get('requires', [])), 'Falta una dependencia documental.')
        require(not any(matches(r) for r in clause['payload'].get('excludes', [])), 'Hay cláusulas incompatibles.')
    # Caller holds BEGIN IMMEDIATE until commit: numbering cannot race.
    number = 'D3-BORRADOR-' + str((db.scalar(select(func.count()).select_from(DocumentRecord)) or 0) + 1).zfill(6)
    data_blocks = [{'type': 'paragraph', 'text': number + ' — BORRADOR PENDIENTE DE APROBACIÓN. NO FIRMAR. Los textos históricos requieren revisión de sus datos, referencias y anexos.'}]
    labels = {'transfer':'Transferencia bancaria','direct_debit':'Giro de recibos','flatio':'Flatio','housinganywhere':'HousingAnywhere','spotahome':'Spotahome'}
    items = [[VARIABLES[k][0], ('Sí' if v else 'No') if type(v) is bool else labels.get(str(v),str(v))] for k, v in values.items() if v is not None]
    for offset in range(0, len(items), 28):
        data_blocks.append({'type': 'table', 'rows': [['Datos revisables de la reserva', 'Valor'], *items[offset:offset+28]]})
    data_blocks.append({'type':'page_break'})
    data_clause = {'key': 'datos', 'title': 'Ficha de datos del borrador', 'annex': False, 'payload': {'blocks': data_blocks}}
    fam = family(db)
    raw, resolved = render(library.master_bytes(db, json.loads(fam.payload)), [data_clause, *clauses], values)
    row = DocumentRecord(id=str(uuid4()), family_id=fam.id, booking_id=booking_id, snapshot=canonical({'d3_draft': True, 'number': number, 'values': values, 'selection': selection, 'context': ctx, 'resolved': resolved, 'clauses': clauses}), sha256=hashlib.sha256(raw).hexdigest())
    path = library.private_file(db, row.id + '.docx')
    with path.open('xb') as f: f.write(raw)
    db.info.setdefault('document_pending_files', []).append(path)
    db.add(row); db.flush()
    for version_id in {fam.id, *(c['id'] for c in clauses)}:
        db.add(DocumentUse(record_id=row.id, version_id=version_id))
    db.flush()
    return row

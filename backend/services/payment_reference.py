"""Audited reference corrections without changing receipts or their allocations."""
from datetime import datetime, timezone
import json
import os
from uuid import UUID, uuid4

from backend.services.financial_transaction import financial_transaction
from backend.services.payment_assignment_service import digest
from backend.services.payment_correction_service import PaymentCorrectionService


def log_path(database):
    """The application and backup share the same private, database-relative path."""
    filename = 'referencias.jsonl'
    if database.name != 'RentalManager.db':
        filename = database.name + '.' + filename
    return database.with_name(filename)


def read_log(path, lookup=None):
    """Verify the chain before using it. First use needs no pre-created file."""
    if path.is_symlink() or path.is_junction():
        raise ValueError('Ruta de historial de referencias no válida.')
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return b'', []
    rows, seen, latest = [], set(), {}
    previous = ''
    try:
        for line in raw.splitlines():
            row = json.loads(line)
            checksum = row.pop('checksum')
            key = row['request_key']
            payment = row['payment_id']
            if (row['previous'] != previous or digest(row) != checksum or key in seen
                    or (payment in latest and latest[payment] != (row['booking_id'], row['before']))):
                raise ValueError
            if payment not in latest and lookup is not None:
                if lookup(payment) != (row['booking_id'], row['before']):
                    raise ValueError
            row['checksum'] = previous = checksum
            seen.add(key)
            latest[payment] = (row['booking_id'], row['after'])
            rows.append(row)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError('No se pudo verificar el historial de referencias.') from None
    return raw, rows


def _append(path, raw, event):
    # The same SQLite writer lock serializes confirmations and the backup snapshot.
    # Publish one complete file so readers cannot observe a partial final line.
    tmp = path.with_name(f'.{path.name}.{uuid4().hex}.tmp')
    try:
        with tmp.open('xb') as log:
            log.write(raw)
            if raw and not raw.endswith(b'\n'):
                log.write(b'\n')
            log.write((json.dumps(event, ensure_ascii=False) + '\n').encode())
            log.flush()
            os.fsync(log.fileno())
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise ValueError('No se pudo guardar la corrección de referencia.') from None


def reference_context(db, booking_id, history=None):
    path = db.info.get('reference_log')
    if not path:
        return dict(reference_enabled=False, reference_history=[], references={})
    if history is None:
        _, history = read_log(path)
    rows = [r for r in history if r['booking_id'] == booking_id]
    return dict(reference_enabled=True, reference_history=rows,
                references={r['payment_id']: r['after'] for r in rows})


def preview(db, booking_id, payment_id, reference, reason, *, history=None):
    view = PaymentCorrectionService().form(db, booking_id, payment_id)
    if view['blockers']:
        raise ValueError(' '.join(view['blockers']))
    payment = view['payment']
    context = reference_context(db, booking_id, history)
    if not context['reference_enabled']:
        raise ValueError('Registro de referencias no disponible.')
    before = context['references'].get(payment_id, payment.external_reference)
    if not reference or len(reference) > 255 or not reference.isprintable() or reference == (before or '').strip():
        raise ValueError('Indique una referencia nueva de hasta 255 caracteres.')
    if not reason or len(reason) > 1000:
        raise ValueError('Indique un motivo de hasta 1000 caracteres.')

    def record(obj):
        return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}

    state = digest([record(payment), [record(r['allocation']) for r in view['rows']],
                    [record(c) for c in view['custodies']], context['reference_history'], reference, reason])
    return dict(before=before, after=reference, reason=reason, fingerprint=state)


def confirm(db, booking_id, payment_id, reference, reason, form):
    if form.get('confirmed') != 'yes':
        raise ValueError('Confirme la referencia revisada.')
    try:
        key = str(UUID(str(form.get('request_key'))))
    except ValueError:
        raise ValueError('Solicitud no válida.') from None
    expected = form.get('expected')
    with financial_transaction(db):
        path = db.info.get('reference_log')
        if not path:
            raise ValueError('Registro de referencias no disponible.')
        raw, rows = read_log(path)
        for row in rows:
            if row['request_key'] == key:
                if (row['booking_id'], row['payment_id'], row['after'], row['reason'], row['fingerprint']) != (
                        booking_id, payment_id, reference, reason, expected):
                    raise ValueError('Solicitud ya utilizada con otros datos.')
                return
        review = preview(db, booking_id, payment_id, reference, reason, history=rows)
        if review['fingerprint'] != expected:
            raise ValueError('Datos modificados. Revise de nuevo la referencia.')
        event = dict(**review, booking_id=booking_id, payment_id=payment_id, request_key=key,
                     created_at=datetime.now(timezone.utc).isoformat(),
                     previous=rows[-1]['checksum'] if rows else '')
        event['checksum'] = digest(event)
        _append(path, raw, event)

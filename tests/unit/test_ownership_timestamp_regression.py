"""Deterministic ownership transitions; all money and identities are synthetic."""
from datetime import date, datetime
from copy import deepcopy
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from backend.models import Owner, PropertyOwnership, Booking, BookingCharge, Payment, PaymentAllocation
from backend.models.owner_settlement import OwnerSettlementLine
from backend.services.settlement_document_service import SettlementDocumentService
from tests.unit.test_owner_settlement_service import sample as original_sample, draft, service


@pytest.fixture
def example(db_session, monkeypatch, request):
    clock = ['2026-10-31 10:00:00']
    raw = db_session.connection().connection.driver_connection
    raw.create_function('current_timestamp', 0, lambda: clock[0])
    data = original_sample.__wrapped__(db_session, monkeypatch, request)
    return data, clock


def state(db):
    return [tuple(r) for r in db.execute(text('SELECT * FROM property_ownerships ORDER BY id'))]


@pytest.mark.parametrize('tick', ['2026-10-31 10:00:00', '2026-10-31 10:00:01'])
def test_ownership_version_after_timestamp_tick(db_session, example, tmp_path, tick):
    data, clock = example
    item = draft(db_session, data)
    service.close(db_session, item.id, item.fingerprint)
    other = draft(db_session, data, 'b')
    service.close(db_session, other.id, other.fingerprint)
    docs = SettlementDocumentService(tmp_path/'documents')
    docs.generate(db_session, item.id)
    pdf = docs.download(db_session, item.id, 1)[1].read_bytes()
    snapshot = deepcopy(item.snapshot)
    lines = [tuple(r) for r in db_session.execute(text('SELECT * FROM owner_settlement_lines ORDER BY id'))]
    clock[0] = tick
    service.version_ownership(db_session, data['property'].id, date(2026, 10, 1),
                              [(data['a'].id, '60'), (data['b'].id, '40')])
    old = service.ownership(db_session, data['property'].id, date(2026, 9, 1), date(2026, 10, 1))
    current = service.ownership(db_session, data['property'].id, date(2026, 10, 1))
    assert sorted(x.ownership_percentage for x in old) == [50, 50]
    assert sorted(x.ownership_percentage for x in current) == [40, 60]
    assert str(old[0].updated_at) == tick
    assert item.snapshot == snapshot
    assert lines == [tuple(r) for r in db_session.execute(text('SELECT * FROM owner_settlement_lines ORDER BY id'))]
    assert docs.download(db_session, item.id, 1)[1].read_bytes() == pdf
    booking = Booking(room_id=data['booking'].room_id, check_in=date(2026,10,1), check_out=date(2026,11,1))
    db_session.add(booking); db_session.flush()
    charge = BookingCharge(booking_id=booking.id,type='rent',concept='Synthetic October',amount=500,
        due_date=date(2026,10,1),service_period_start=date(2026,10,1),service_period_end=date(2026,11,1),
        lifecycle='posted',posted_at=datetime(2026,10,1))
    payment = Payment(booking_id=booking.id,amount=500,effective_date=date(2026,10,15),direction='receipt',
        method='bank_transfer',lifecycle='posted',posted_at=datetime(2026,10,15))
    db_session.add_all([charge,payment]);db_session.flush()
    db_session.add(PaymentAllocation(payment_id=payment.id,charge_id=charge.id,amount=500));db_session.commit()
    service.set_custody(db_session,payment.id,actor='manager')
    for key,expected in [('a','300.00'),('b','200.00')]:
        view=service.preview(db_session,data[key].id,date(2026,10,1),date(2026,11,1),[data['property'].id])
        assert view['errors']==[]
        assert view['totals']['income']==expected
    assert not db_session.execute(text('PRAGMA foreign_key_check')).fetchall()


def test_successive_transitions_owner_entry_exit_and_rollback(db_session, example):
    data, clock = example
    item = draft(db_session, data); service.close(db_session, item.id, item.fingerprint)
    new = Owner(legal_name='Synthetic new owner'); db_session.add(new); db_session.commit()
    clock[0] = '2026-10-31 10:00:01'
    service.version_ownership(db_session, data['property'].id, date(2026, 10, 1), [(data['a'].id, '60'), (data['b'].id, '40')])
    before = state(db_session)
    # Missing owner is discovered after old rows are ended; the entire write rolls back.
    with pytest.raises(ValueError, match='Propietario no encontrado'):
        service.version_ownership(db_session, data['property'].id, date(2026, 10, 15), [(999999, '100')])
    assert state(db_session) == before
    for shares in [[(new.id,'90')],[(new.id,'50'),(new.id,'50')]]:
        with pytest.raises(ValueError):
            service.version_ownership(db_session,data['property'].id,date(2026,10,15),shares)
        assert state(db_session) == before
    service.version_ownership(db_session, data['property'].id, date(2026, 10, 15), [(new.id, '100')])
    assert [r.owner_id for r in service.ownership(db_session,data['property'].id,date(2026,10,16))] == [new.id]
    assert sorted(r.ownership_percentage for r in service.ownership(db_session,data['property'].id,date(2026,10,2))) == [40,60]
    with pytest.raises(ValueError):
        service.version_ownership(db_session,data['property'].id,date(2026,11,1),[(new.id,'100')])


@pytest.mark.parametrize('assignment', ["ownership_percentage=51", "owner_id=999999", "active=0", "effective_from='2026-08-01'", "updated_at='2099-01-01'", "effective_until='2026-09-10', active=0, updated_at=CURRENT_TIMESTAMP"])
def test_sql_rejects_rewriting_consumed_history(db_session, example, assignment):
    data, clock = example
    item = draft(db_session,data); service.close(db_session,item.id,item.fingerprint)
    before = state(db_session)
    with pytest.raises(IntegrityError):
        db_session.execute(text('UPDATE property_ownerships SET '+assignment+' WHERE id=(SELECT ownership_id FROM owner_settlement_lines LIMIT 1)'))
    db_session.rollback()
    assert state(db_session) == before
    with pytest.raises(ValueError):
        service.version_ownership(db_session,data['property'].id,date(2026,9,15),[(data['a'].id,'100')])
    assert state(db_session) == before


@pytest.mark.parametrize('assignment', ["active=1", "effective_until='2026-10-15', updated_at=CURRENT_TIMESTAMP", "updated_at=CURRENT_TIMESTAMP"])
def test_ended_historical_ownership_is_not_rewritten(db_session, example, assignment):
    data, clock = example
    item=draft(db_session,data); service.close(db_session,item.id,item.fingerprint)
    service.version_ownership(db_session,data['property'].id,date(2026,10,1),[(data['a'].id,'100')])
    before=state(db_session);clock[0]='2026-10-31 10:00:02'
    with pytest.raises(IntegrityError):
        db_session.execute(text('UPDATE property_ownerships SET '+assignment+' WHERE id=(SELECT ownership_id FROM owner_settlement_lines LIMIT 1)'))
    db_session.rollback()
    assert state(db_session)==before

"""Explicitly reviewed full-stay plans; no payments and no implicit corrections."""
import hashlib
import json

from backend.models.booking import Booking
from backend.models.booking_charge import BookingCharge
from backend.services.financial_service import FinancialService
from backend.services.financial_transaction import financial_transaction


class CollectionPlanService:
    def __init__(self):
        self.finance = FinancialService()

    def review_token(self, booking, terms):
        rows = self.finance.preview_for_booking(booking, terms, include_deposit=True)
        value = [booking.id, str(booking.economic_management_start), str(booking.economic_management_start_configured_at), terms.id, [self.finance.plan_signature(row) for row in rows]]
        return hashlib.sha256(json.dumps(value).encode()).hexdigest()

    def generate(self, db, booking_id, terms_id, *, review_token, include_deposit=False):
        with financial_transaction(db):
            booking = db.get(Booking, booking_id)
            terms = self.finance.repository.get_terms(db, terms_id)
            if not booking or not terms:
                raise ValueError('Reserva o condiciones no encontradas.')
            if len(self.finance.repository.list_terms(db, booking_id)) != 1:
                raise ValueError('Las múltiples versiones de renta requieren revisión y no están habilitadas.')
            if review_token != self.review_token(booking, terms):
                raise ValueError('El calendario ha cambiado. Recargue y revise el plan antes de confirmarlo.')
            rows, existing = self.finance.checked_plan(db, booking_id, terms_id, include_deposit=include_deposit)
            now = self.finance._now()
            for row in rows:
                charge = existing.get(row.generation_key)
                if charge is None:
                    charge = BookingCharge(booking_id=booking_id, financial_terms_id=terms_id,
                        direction='debit', **{key: getattr(row, key) for key in (
                            'type', 'concept', 'service_period_start', 'service_period_end',
                            'due_date', 'amount', 'currency', 'generation_key')})
                    db.add(charge)
                if charge.lifecycle != 'posted':
                    charge.lifecycle = 'posted'
                    charge.posted_at = now
            db.flush()

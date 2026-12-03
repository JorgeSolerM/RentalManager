"""Install the directed migration guards in metadata-created test databases only."""
from sqlalchemy import event, inspect
from backend.database.base import Base

# The directed migration is the single source of SQL. Do not duplicate its guards.
import importlib.util
from pathlib import Path
_revision_path = Path(__file__).resolve().parents[1] / 'alembic/versions/7de4f691ab56_economic_history_and_deposits.py'
_spec = importlib.util.spec_from_file_location('economic_history_revision', _revision_path)
_revision = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_revision)
SQL = _revision.SQL


def install(connection):
    # Partial metadata fixtures cannot represent economic invariants. Full application
    # metadata and migrated databases always contain these tables.
    required={'booking_economic_operations','payment_correction_operations','owner_recovery_adjustments'}
    if not required.issubset(set(inspect(connection).get_table_names())):
        return
    connection.exec_driver_sql('DROP TRIGGER IF EXISTS corrected_payment_immutable')
    for statement in SQL:
        connection.exec_driver_sql(statement)
    ensure_historical(connection)
    # Apply the same successor guard as the directed migration, not a second definition.
    path = _revision_path.with_name('8ef507a2bc67_reconcile_shared_billing.py')
    spec = importlib.util.spec_from_file_location('ownership_transition_revision', path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    actual = connection.exec_driver_sql("SELECT sql FROM sqlite_master WHERE name=?", (module.NAME,)).scalar()
    if module.normalize(actual or '') != module.normalize(module.current_sql()):
        module.replace_guard(connection, module.previous_sql(), module.current_sql())

@event.listens_for(Base.metadata, 'after_create')
def after_create(metadata, connection, **kwargs):
    install(connection)

# Metadata creation must retain existing append-only invariants too. Names are
# the historical trigger names, so migrated installations get no duplicate guards.
HISTORICAL = [('allocation_operation_no_delete', 'payment_allocation_operations', 'DELETE', ''),
 ('allocation_operation_no_update', 'payment_allocation_operations', 'UPDATE', ''),
 ('correction_audit_no_delete', 'payment_correction_operations', 'DELETE', ''),
 ('correction_audit_no_update', 'payment_correction_operations', 'UPDATE', ''),
 ('early_termination_immutable_delete', 'booking_early_terminations', 'DELETE', ''),
 ('early_termination_immutable_update', 'booking_early_terminations', 'UPDATE', ''),
 ('expense_correction_operations_delete', 'expense_correction_operations', 'DELETE', ''),
 ('expense_correction_operations_update', 'expense_correction_operations', 'UPDATE', ''),
 ('expense_payment_void_operations_delete', 'expense_payment_void_operations', 'DELETE', ''),
 ('expense_payment_void_operations_update', 'expense_payment_void_operations', 'UPDATE', ''),
 ('expense_payments_immutable_delete', 'expense_payments', 'DELETE', ''),
 ('immutable_fee_compensation_runs_delete', 'fee_compensation_runs', 'DELETE', ''),
 ('immutable_fee_compensation_runs_update', 'fee_compensation_runs', 'UPDATE', ''),
 ('immutable_fee_compensations_delete', 'fee_compensations', 'DELETE', ''),
 ('immutable_fee_compensations_update', 'fee_compensations', 'UPDATE', ''),
 ('immutable_fee_funds_delete', 'fee_funds', 'DELETE', ''),
 ('immutable_fee_funds_update', 'fee_funds', 'UPDATE', ''),
 ('immutable_fee_obligation_adjustments_delete', 'fee_obligation_adjustments', 'DELETE', ''),
 ('immutable_fee_obligation_adjustments_update', 'fee_obligation_adjustments', 'UPDATE', ''),
 ('immutable_fee_obligations_delete', 'fee_obligations', 'DELETE', ''),
 ('immutable_fee_obligations_update', 'fee_obligations', 'UPDATE', ''),
 ('immutable_management_fee_invoice_lines_delete', 'management_fee_invoice_lines', 'DELETE', ''),
 ('immutable_management_fee_invoice_lines_update', 'management_fee_invoice_lines', 'UPDATE', ''),
 ('immutable_management_fee_invoice_sources_delete', 'management_fee_invoice_sources', 'DELETE', ''),
 ('immutable_management_fee_invoice_sources_update', 'management_fee_invoice_sources', 'UPDATE', ''),
 ('loss_comp_application_no_delete', 'owner_loss_compensation_applications', 'DELETE', ''),
 ('loss_comp_application_no_update', 'owner_loss_compensation_applications', 'UPDATE', ''),
 ('loss_comp_authorization_no_delete', 'owner_loss_compensation_authorizations', 'DELETE', ''),
 ('loss_comp_authorization_no_update', 'owner_loss_compensation_authorizations', 'UPDATE', ''),
 ('owner_bank_credit_identities_no_delete', 'owner_bank_credit_identities', 'DELETE', ''),
 ('owner_bank_credit_identities_no_update', 'owner_bank_credit_identities', 'UPDATE', ''),
 ('owner_payout_reviews_no_delete', 'owner_payout_reviews', 'DELETE', ''),
 ('owner_payout_reviews_no_update', 'owner_payout_reviews', 'UPDATE', ''),
 ('owner_payouts_immutable_delete', 'owner_payouts', 'DELETE', ''),
 ('owner_payouts_immutable_update', 'owner_payouts', 'UPDATE', ''),
 ('owner_recovery_attributions_no_delete', 'owner_recovery_attributions', 'DELETE', ''),
 ('owner_recovery_attributions_no_update', 'owner_recovery_attributions', 'UPDATE', ''),
 ('owner_recovery_return_links_no_delete', 'owner_recovery_return_links', 'DELETE', ''),
 ('owner_recovery_return_links_no_update', 'owner_recovery_return_links', 'UPDATE', ''),
 ('owner_settlement_lines_immutable_delete', 'owner_settlement_lines', 'DELETE', ''),
 ('owner_settlement_lines_immutable_update', 'owner_settlement_lines', 'UPDATE', ''),
 ('owner_transfer_identities_no_delete', 'owner_transfer_identities', 'DELETE', ''),
 ('owner_transfer_identities_no_update', 'owner_transfer_identities', 'UPDATE', ''),
 ('owner_transfer_incident_operations_no_delete', 'owner_transfer_incident_operations', 'DELETE', ''),
 ('owner_transfer_incident_operations_no_update', 'owner_transfer_incident_operations', 'UPDATE', ''),
 ('owner_transfer_incidents_no_delete', 'owner_transfer_incidents', 'DELETE', ''),
 ('owner_transfer_incidents_no_update', 'owner_transfer_incidents', 'UPDATE', ''),
 ('owner_transfer_outflows_no_delete', 'owner_transfer_outflows', 'DELETE', ''),
 ('owner_transfer_outflows_no_update', 'owner_transfer_outflows', 'UPDATE', ''),
 ('owner_transfer_recoveries_no_delete', 'owner_transfer_recoveries', 'DELETE', ''),
 ('owner_transfer_recoveries_no_update', 'owner_transfer_recoveries', 'UPDATE', ''),
 ('payout_correction_no_delete', 'owner_payout_correction_operations', 'DELETE', ''),
 ('payout_correction_no_update', 'owner_payout_correction_operations', 'UPDATE', ''),
 ('payout_return_no_delete', 'owner_payout_returns', 'DELETE', ''),
 ('payout_return_no_update', 'owner_payout_returns', 'UPDATE', ''),
 ('recovery_adjustment_no_delete', 'owner_recovery_adjustments', 'DELETE', ''),
 ('recovery_adjustment_no_update', 'owner_recovery_adjustments', 'UPDATE', ''),
 ('regularization_no_delete', 'owner_transfer_regularizations', 'DELETE', ''),
 ('regularization_no_update', 'owner_transfer_regularizations', 'UPDATE', ''),
 ('owner_settlements_closed_update', 'owner_settlements', 'UPDATE', "WHEN OLD.status='closed'"),
 ('owner_settlements_closed_delete', 'owner_settlements', 'DELETE', "WHEN OLD.status='closed'")]

def ensure_historical(connection):
    tables=set(inspect(connection).get_table_names())
    for name,table,action,condition in HISTORICAL:
        if table in tables:
            connection.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS {name} BEFORE {action} ON {table} {condition} BEGIN SELECT RAISE(ABORT,'Financial history is immutable'); END")

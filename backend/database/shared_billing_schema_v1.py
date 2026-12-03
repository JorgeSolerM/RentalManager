"""Frozen shared billing DDL v1. Migration-only; never imports application models."""
import ast
from pathlib import Path
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
TABLES = ('fee_compensation_runs', 'invoice_issuer_profiles', 'invoice_series', 'owner_fiscal_identities', 'management_fee_invoices', 'management_fee_invoice_lines', 'fee_tax_configurations', 'fee_funds', 'fee_obligations', 'invoice_rectification_notices', 'management_fee_invoice_sources', 'fee_compensations', 'fee_obligation_adjustments')
FISCAL_TABLES = ('fiscal_chain_states', 'fiscal_submission_attempts', 'fiscal_submissions', 'invoice_fiscal_records')
APPEND_ONLY = ('fee_obligations', 'fee_obligation_adjustments', 'fee_funds', 'fee_compensations', 'fee_compensation_runs', 'management_fee_invoice_lines', 'management_fee_invoice_sources', 'invoice_rectification_notices')

def historical_trigger(name):
    path = Path(__file__).resolve().parents[2] / 'alembic/versions/289fa146bc01_owner_transfer_incidents.py'
    values = [n.value for n in ast.walk(ast.parse(path.read_text(encoding='utf-8'))) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith('CREATE TRIGGER '+name+' ')]
    if len(values) != 1:
        raise RuntimeError('Ambiguous historical trigger: '+name)
    return values[0]


def normalize(sql):
    return ' '.join(sql.replace('IF NOT EXISTS ', '').split())


def signature(connection, tables=TABLES):
    return {(kind,name): normalize(sql) for kind,name,table,sql in connection.exec_driver_sql('SELECT type,name,tbl_name,sql FROM sqlite_master WHERE sql IS NOT NULL') if table in tables}


def begin_atomic(connection):
    if connection.dialect.name != 'sqlite':
        raise RuntimeError('This frozen repair supports SQLite only.')
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql('BEGIN IMMEDIATE')


def ensure(connection):
    begin_atomic(connection)
    present = set(sa.inspect(connection).get_table_names()) & set(TABLES)
    if not present:
        create(Operations(MigrationContext.configure(connection)))
        return
    if present != set(TABLES):
        raise RuntimeError('Incomplete shared billing schema; no automatic repair.')
    engine = sa.create_engine('sqlite://')
    try:
        with engine.begin() as reference:
            create(Operations(MigrationContext.configure(reference)))
            expected = signature(reference)
    finally:
        engine.dispose()
    actual = signature(connection)
    # These three guards belong to the later economic revision; validate them if present.
    path = Path(__file__).resolve().parents[2] / 'alembic/versions/7de4f691ab56_economic_history_and_deposits.py'
    tree = ast.parse(path.read_text(encoding='utf-8'))
    sql = ast.literal_eval(next(n.value for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='SQL' for t in n.targets)))
    later = {('trigger',statement.split('EXISTS ',1)[1].split()[0]):normalize(statement) for statement in sql if any(name in statement for name in ('a01_issued_insert_management_fee_invoice_lines','a01_issued_insert_management_fee_invoice_sources','a01_used_series_delete'))}
    for key in actual.keys() & later.keys():
        if actual[key] != later[key]:
            raise RuntimeError('Incompatible later billing guard: '+key[1])
    base_actual = {k:v for k,v in actual.items() if k not in later}
    transfer = ('trigger','transfer_incident_blocks_compensation')
    missing_transfer = transfer not in base_actual
    if missing_transfer:
        base_actual[transfer] = expected[transfer]
    if base_actual != expected:
        raise RuntimeError('Incompatible shared billing DDL; no automatic repair.')
    if missing_transfer:
        connection.exec_driver_sql(historical_trigger(transfer[1]))


def create(op):
    op.create_table('fee_compensation_runs',
        sa.Column('request_key', sa.String(length=36), nullable=False),
        sa.Column('fingerprint', sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint('request_key')
        )
    op.create_table('invoice_issuer_profiles',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('identity', sa.JSON(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.PrimaryKeyConstraint('id')
        )
    op.create_table('invoice_series',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('issuer_id', sa.Integer(), nullable=False),
        sa.Column('prefix', sa.String(length=40), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('document_type', sa.String(length=12), nullable=False),
        sa.Column('fiscal_year', sa.Integer(), nullable=True),
        sa.Column('counter', sa.Integer(), nullable=False),
        sa.Column('padding', sa.Integer(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.CheckConstraint("document_type IN ('ordinary','rectifying')", name='ck_invoice_series_type'),
        sa.CheckConstraint('counter >= 0 AND padding >= 1 AND padding <= 12', name='ck_invoice_series_counter'),
        sa.ForeignKeyConstraint(['issuer_id'], ['invoice_issuer_profiles.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('issuer_id', 'prefix', name='uq_invoice_series_prefix')
        )
    op.create_table('owner_fiscal_identities',
        sa.Column('owner_id', sa.Integer(), nullable=False),
        sa.Column('identification_type', sa.String(length=12), nullable=False),
        sa.Column('identification_country', sa.String(length=2), nullable=True),
        sa.Column('business_recipient', sa.Boolean(), nullable=True),
        sa.ForeignKeyConstraint(['owner_id'], ['owners.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('owner_id')
        )
    op.create_table('management_fee_invoices',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('settlement_id', sa.Integer(), nullable=False),
        sa.Column('owner_id', sa.Integer(), nullable=False),
        sa.Column('issuer_id', sa.Integer(), nullable=False),
        sa.Column('series_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('number', sa.String(length=60), nullable=True),
        sa.Column('issue_date', sa.Date(), nullable=False),
        sa.Column('snapshot', sa.JSON(), nullable=False),
        sa.Column('fingerprint', sa.String(length=64), nullable=False),
        sa.Column('request_key', sa.String(length=36), nullable=False),
        sa.Column('issued_at', sa.DateTime(), nullable=True),
        sa.Column('document_type', sa.String(length=12), nullable=False),
        sa.Column('corrects_invoice_id', sa.Integer(), nullable=True),
        sa.Column('correction_reason', sa.String(length=500), nullable=True),
        sa.CheckConstraint("(status='draft' AND number IS NULL AND issued_at IS NULL) OR (status='issued' AND number IS NOT NULL AND issued_at IS NOT NULL)", name='ck_fee_invoice_issued'),
        sa.CheckConstraint("status IN ('draft','issued')", name='ck_fee_invoice_status'),
        sa.ForeignKeyConstraint(['corrects_invoice_id'], ['management_fee_invoices.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['issuer_id'], ['invoice_issuer_profiles.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['owner_id'], ['owners.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['series_id'], ['invoice_series.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['settlement_id'], ['owner_settlements.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('issuer_id', 'number', name='uq_fee_invoice_number'),
        sa.UniqueConstraint('request_key'),
        sa.UniqueConstraint('settlement_id')
        )
    op.create_table('management_fee_invoice_lines',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('invoice_id', sa.Integer(), nullable=False),
        sa.Column('property_id', sa.Integer(), nullable=False),
        sa.Column('snapshot', sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(['invoice_id'], ['management_fee_invoices.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['property_id'], ['properties.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id')
        )
    op.create_index(op.f('ix_management_fee_invoice_lines_invoice_id'), 'management_fee_invoice_lines', ['invoice_id'], unique=False)
    op.create_table('fee_tax_configurations',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('terms_id', sa.Integer(), nullable=False),
        sa.Column('configuration', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.ForeignKeyConstraint(['terms_id'], ['management_fee_terms.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('terms_id')
        )
    op.create_table('fee_funds',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('owner_id', sa.Integer(), nullable=False),
        sa.Column('settlement_id', sa.Integer(), nullable=False),
        sa.Column('source_line_id', sa.Integer(), nullable=False),
        sa.Column('effective_date', sa.Date(), nullable=False),
        sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.CheckConstraint('amount > 0', name='ck_fee_fund_amount'),
        sa.ForeignKeyConstraint(['owner_id'], ['owners.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['settlement_id'], ['owner_settlements.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['source_line_id'], ['owner_settlement_lines.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_line_id')
        )
    op.create_index(op.f('ix_fee_funds_owner_id'), 'fee_funds', ['owner_id'], unique=False)
    op.create_table('fee_obligations',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('owner_id', sa.Integer(), nullable=False),
        sa.Column('settlement_id', sa.Integer(), nullable=False),
        sa.Column('source_line_id', sa.Integer(), nullable=False),
        sa.Column('source_key', sa.String(length=120), nullable=False),
        sa.Column('kind', sa.String(length=24), nullable=False),
        sa.Column('effective_date', sa.Date(), nullable=False),
        sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('snapshot', sa.JSON(), nullable=False),
        sa.CheckConstraint("kind IN ('expense_advance','management_fee','other_adjustment')", name='ck_fee_obligation_kind'),
        sa.CheckConstraint('amount > 0', name='ck_fee_obligation_amount'),
        sa.ForeignKeyConstraint(['owner_id'], ['owners.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['settlement_id'], ['owner_settlements.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['source_line_id'], ['owner_settlement_lines.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('owner_id', 'source_key', name='uq_fee_obligation_source')
        )
    op.create_index(op.f('ix_fee_obligations_owner_id'), 'fee_obligations', ['owner_id'], unique=False)
    op.create_table('invoice_rectification_notices',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('invoice_id', sa.Integer(), nullable=False),
        sa.Column('source_line_id', sa.Integer(), nullable=False),
        sa.Column('reason', sa.String(length=255), nullable=False),
        sa.ForeignKeyConstraint(['invoice_id'], ['management_fee_invoices.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['source_line_id'], ['owner_settlement_lines.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_line_id')
        )
    op.create_table('management_fee_invoice_sources',
        sa.Column('line_id', sa.Integer(), nullable=False),
        sa.Column('source_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['line_id'], ['management_fee_invoice_lines.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['source_id'], ['owner_settlement_lines.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('line_id', 'source_id'),
        sa.UniqueConstraint('source_id')
        )
    op.create_table('fee_compensations',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('obligation_id', sa.Integer(), nullable=False),
        sa.Column('fund_id', sa.Integer(), nullable=False),
        sa.Column('settlement_id', sa.Integer(), nullable=False),
        sa.Column('effective_date', sa.Date(), nullable=False),
        sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('direction', sa.String(length=12), nullable=False),
        sa.Column('corrects_id', sa.Integer(), nullable=True),
        sa.Column('request_key', sa.String(length=100), nullable=False),
        sa.Column('reason', sa.String(length=255), nullable=True),
        sa.CheckConstraint("(direction = 'application' AND corrects_id IS NULL) OR (direction = 'reversal' AND corrects_id IS NOT NULL)", name='ck_fee_compensation_correction'),
        sa.CheckConstraint("direction IN ('application','reversal')", name='ck_fee_compensation_direction'),
        sa.CheckConstraint('amount > 0', name='ck_fee_compensation_amount'),
        sa.ForeignKeyConstraint(['corrects_id'], ['fee_compensations.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['fund_id'], ['fee_funds.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['obligation_id'], ['fee_obligations.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['settlement_id'], ['owner_settlements.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('request_key')
        )
    op.create_index(op.f('ix_fee_compensations_fund_id'), 'fee_compensations', ['fund_id'], unique=False)
    op.create_index(op.f('ix_fee_compensations_obligation_id'), 'fee_compensations', ['obligation_id'], unique=False)
    op.create_table('fee_obligation_adjustments',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('obligation_id', sa.Integer(), nullable=False),
        sa.Column('settlement_id', sa.Integer(), nullable=False),
        sa.Column('source_key', sa.String(length=120), nullable=False),
        sa.Column('effective_date', sa.Date(), nullable=False),
        sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('reason', sa.String(length=255), nullable=False),
        sa.CheckConstraint('amount != 0', name='ck_fee_adjustment_amount'),
        sa.ForeignKeyConstraint(['obligation_id'], ['fee_obligations.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['settlement_id'], ['owner_settlements.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('source_key')
        )
    op.create_index(op.f('ix_fee_obligation_adjustments_obligation_id'), 'fee_obligation_adjustments', ['obligation_id'], unique=False)
    op.execute("CREATE UNIQUE INDEX uq_invoice_taxpayer_number ON management_fee_invoices(json_extract(snapshot, '$.issuer.tax_id'), number) WHERE status='issued'")
    for table in APPEND_ONLY:
            for operation in ('UPDATE','DELETE'):
                op.execute(f"CREATE TRIGGER immutable_{table}_{operation.lower()} BEFORE {operation} ON {table} BEGIN SELECT RAISE(ABORT, 'Immutable billing history'); END")
    for operation in ('UPDATE','DELETE'):
            op.execute(f"CREATE TRIGGER immutable_issued_invoice_{operation.lower()} BEFORE {operation} ON management_fee_invoices WHEN OLD.status='issued' BEGIN SELECT RAISE(ABORT, 'Issued invoice is immutable'); END")
    op.execute("CREATE TRIGGER immutable_used_series BEFORE UPDATE ON invoice_series WHEN OLD.counter>0 AND (NEW.counter<OLD.counter OR NEW.prefix!=OLD.prefix OR NEW.issuer_id!=OLD.issuer_id OR NEW.padding!=OLD.padding OR NEW.document_type!=OLD.document_type OR NEW.fiscal_year IS NOT OLD.fiscal_year) BEGIN SELECT RAISE(ABORT, 'Used series identity is immutable'); END")

    op.execute(historical_trigger("transfer_incident_blocks_compensation"))

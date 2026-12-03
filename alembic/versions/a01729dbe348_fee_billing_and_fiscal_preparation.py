"""Historical repair authorized 2026-12-02: fiscal extension of shared billing.
No activation, submission or model-derived DDL.
"""
from alembic import op
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from backend.database.shared_billing_schema_v1 import ensure, signature, FISCAL_TABLES
revision='a01729dbe348'
down_revision='b1283aedf459'
branch_labels=None
depends_on=None # Keep existing fiscal installations' ancestry truthful.

def upgrade():
    connection=op.get_bind()
    versions=set(connection.exec_driver_sql('SELECT version_num FROM alembic_version').scalars())
    if not versions.intersection({'70a1b2c3d4e5','7de4f691ab56','8ef507a2bc67'}):
        raise RuntimeError("Upgrade the economic shared core first; fiscal ancestry is not rewritten.")
    ensure(connection)
    present=set(sa.inspect(connection).get_table_names()) & set(FISCAL_TABLES)
    if not present:
        _create_extension(op)
        return
    if present != set(FISCAL_TABLES):
        raise RuntimeError('Incomplete fiscal extension; no automatic repair.')
    engine=sa.create_engine('sqlite://')
    try:
        with engine.begin() as reference:
            _create_extension(Operations(MigrationContext.configure(reference)))
            expected=signature(reference,FISCAL_TABLES)
        if signature(connection,FISCAL_TABLES)!=expected:
            raise RuntimeError('Incompatible fiscal extension; no automatic repair.')
    finally:
        engine.dispose()

def _create_extension(op):
    op.create_table('fiscal_chain_states',
        sa.Column('chain_key', sa.String(length=160), nullable=False),
        sa.Column('last_record_id', sa.Integer(), nullable=True),
        sa.Column('last_hash', sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint('chain_key')
        )
    op.create_table('invoice_fiscal_records',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('invoice_id', sa.Integer(), nullable=False),
        sa.Column('chain_key', sa.String(length=160), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('payload', sa.JSON(), nullable=False),
        sa.Column('generated_at', sa.String(length=40), nullable=False),
        sa.Column('hash', sa.String(length=64), nullable=False),
        sa.Column('previous_record_id', sa.Integer(), nullable=True),
        sa.CheckConstraint("kind IN ('alta','subsanacion','anulacion')", name='ck_fiscal_record_kind'),
        sa.ForeignKeyConstraint(['chain_key'], ['fiscal_chain_states.chain_key'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['invoice_id'], ['management_fee_invoices.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['previous_record_id'], ['invoice_fiscal_records.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id')
        )
    op.create_index('uq_invoice_initial_alta', 'invoice_fiscal_records', ['invoice_id'], unique=True, sqlite_where=sa.text("kind = 'alta'"))
    op.create_table('fiscal_submissions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('record_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('environment', sa.String(length=12), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.CheckConstraint("status IN ('pending','sending','accepted','accepted_with_errors','rejected','unknown','retry_pending')", name='ck_fiscal_submission_status'),
        sa.ForeignKeyConstraint(['record_id'], ['invoice_fiscal_records.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('record_id')
        )
    op.create_table('fiscal_submission_attempts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('submission_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
        sa.Column('result', sa.String(length=30), nullable=False),
        sa.Column('response', sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(['submission_id'], ['fiscal_submissions.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id')
        )
    for table in ('invoice_fiscal_records','fiscal_submission_attempts'):
        for action in ('UPDATE','DELETE'):
            op.execute(f"CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, 'Immutable billing history'); END")

def downgrade():
    connection=op.get_bind()
    if any(connection.exec_driver_sql('SELECT COUNT(*) FROM '+t).scalar() for t in FISCAL_TABLES):
        raise RuntimeError('Fiscal history must be preserved.')
    for table in ('fiscal_submission_attempts','fiscal_submissions','invoice_fiscal_records','fiscal_chain_states'):
        op.drop_table(table)

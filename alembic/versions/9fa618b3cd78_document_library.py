"""D2 documentary library only; no fiscal or economic schema changes."""
from alembic import op
from backend.database.document_schema_v1 import DDL, GUARDS, TABLES

revision = '9fa618b3cd78'
down_revision = '8ef507a2bc67'
branch_labels = None
depends_on = None


def upgrade():
    for sql in DDL + GUARDS:
        op.execute(sql)


def downgrade():
    connection = op.get_bind()
    # Refuse even a populated draft library: rollback must not erase decisions.
    if any(connection.exec_driver_sql('SELECT 1 FROM ' + table + ' LIMIT 1').first() for table in TABLES):
        raise RuntimeError('Document library contains history; destructive downgrade refused.')
    for table in reversed(TABLES):
        op.drop_table(table)

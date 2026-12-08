"""Isolated maintenance proposal; adds four tables, no economic table changes."""
from alembic import op
from backend.models.maintenance import TABLES,install_guards
revision='b7e56f931012'
down_revision='a6d45e820901'
branch_labels=None
depends_on=None

def upgrade():
 connection=op.get_bind()
 for table in TABLES:table.create(connection)
 install_guards(connection)

def downgrade():
 connection=op.get_bind()
 if any(connection.exec_driver_sql('SELECT 1 FROM '+table.name+' LIMIT 1').first() for table in TABLES):raise RuntimeError('Maintenance history exists; destructive downgrade refused.')
 for table in reversed(TABLES):table.drop(connection)

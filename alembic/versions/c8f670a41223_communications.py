"""Isolated communications proposal: three private tables and 16 starter templates."""
from alembic import op
from backend.models.communication import TABLES,CommunicationTemplate,install_guards
from backend.services.communication_catalog import initial_rows
revision='c8f670a41223'
down_revision='b7e56f931012'
branch_labels=None
depends_on=None

def upgrade():
 connection=op.get_bind()
 for table in TABLES:table.create(connection)
 install_guards(connection)
 connection.execute(CommunicationTemplate.__table__.insert(),list(initial_rows()))

def downgrade():
 # Versions are also history: never discard templates or prepared personal messages.
 raise RuntimeError('Communications history must be retained; restore code without dropping its tables.')

"""Own the frozen shared billing schema independently of fiscal transport."""
from alembic import op
from backend.database.shared_billing_schema_v1 import ensure
revision='70a1b2c3d4e5'
down_revision='6cd3e580fa45'
branch_labels=None
depends_on=None

def upgrade():
    ensure(op.get_bind())

def downgrade():
    raise RuntimeError('Shared billing schema is preserved; destructive downgrade is not supported.')

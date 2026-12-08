"""D4/D5 isolated proposal: append-only private archive, no business changes."""
from alembic import op
from backend.models.document_archive import DocumentAttachment,install_archive_guards
revision='a6d45e820901'
down_revision='9fa618b3cd78'
branch_labels=None
depends_on=None
def upgrade():
    DocumentAttachment.__table__.create(op.get_bind())
    install_archive_guards(op.get_bind())
def downgrade():
    connection=op.get_bind()
    if connection.exec_driver_sql('SELECT 1 FROM document_attachments LIMIT 1').first():
        raise RuntimeError('Archive contains history; destructive downgrade refused.')
    op.drop_table('document_attachments')

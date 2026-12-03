"""Reconcile deployed 7de installations without replaying its migrations."""
from alembic import op
from backend.database.shared_billing_schema_v1 import ensure, normalize
import ast
from pathlib import Path
revision='8ef507a2bc67'
down_revision='7de4f691ab56'
branch_labels=None
depends_on=None

NAME = 'a01_property_ownerships_update'


def previous_sql():
    tree = ast.parse(Path(__file__).with_name('7de4f691ab56_economic_history_and_deposits.py').read_text(encoding='utf-8'))
    statements = ast.literal_eval(next(n.value for n in tree.body if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == 'SQL' for t in n.targets)))
    return next(sql for sql in statements if 'EXISTS ' + NAME + ' ' in sql)


def current_sql():
    # Keep every historical-field and consumed-period predicate from the frozen guard.
    return previous_sql().replace('NEW.updated_at IS OLD.updated_at AND ',
        "OLD.active=1 AND NEW.active=0 AND OLD.effective_until IS NULL AND "
        "NEW.updated_at IS CURRENT_TIMESTAMP AND NEW.updated_at>=OLD.updated_at AND ")


def replace_guard(connection, expected, replacement):
    actual = connection.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", (NAME,)).scalar()
    if normalize(actual or '') != normalize(expected):
        raise RuntimeError('Unexpected ownership guard; refusing automatic replacement.')
    connection.exec_driver_sql('DROP TRIGGER ' + NAME)
    connection.exec_driver_sql(replacement)


def upgrade():
    connection=op.get_bind()
    ensure(connection)
    tree=ast.parse(Path(__file__).with_name('7de4f691ab56_economic_history_and_deposits.py').read_text(encoding='utf-8'))
    expected=ast.literal_eval(next(n.value for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='SQL' for t in n.targets)))
    actual=dict(connection.exec_driver_sql("SELECT name,sql FROM sqlite_master WHERE type='trigger' ").fetchall())
    for sql in expected:
        name=sql.split('EXISTS ',1)[1].split()[0]
        if normalize(actual.get(name,''))!=normalize(sql):
            raise RuntimeError('Missing or incompatible economic protection: '+name)
    if connection.exec_driver_sql('PRAGMA quick_check').scalar()!='ok' or connection.exec_driver_sql('PRAGMA foreign_key_check').fetchone():
        raise RuntimeError('Database integrity failed; no automatic data repairs.')
    replace_guard(connection, previous_sql(), current_sql())

def downgrade():
    connection=op.get_bind()
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql('BEGIN IMMEDIATE')
    replace_guard(connection, current_sql(), previous_sql())

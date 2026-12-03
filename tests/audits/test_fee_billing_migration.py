"""Optional fiscal schema only on synthetic SQLite; never starts fiscal services."""
import sqlite3
import pytest
from alembic import command
from alembic.config import Config
from tests.audits.test_shared_billing_repair import migrate, data, schema, LATEST

@pytest.mark.alembic_audit
def test_fee_billing_upgrade_downgrade_reupgrade(tmp_path,monkeypatch):
    path=tmp_path/'billing.db';migrate(path)
    monkeypatch.setenv('DATABASE_URL','sqlite:///'+path.as_posix())
    monkeypatch.setenv('ALEMBIC_REQUIRE_TEMPORARY_DATABASE','1')
    cfg=Config('alembic.ini')
    before=data(path)
    command.upgrade(cfg,'a01729dbe348')
    command.downgrade(cfg,'a01729dbe348@b1283aedf459')
    assert data(path)==before
    command.upgrade(cfg,'a01729dbe348')
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO fiscal_chain_states(chain_key) VALUES ('SYNTHETIC')")
    state=data(path);objects=schema(path)
    with pytest.raises(RuntimeError,match='preserved'):
        command.downgrade(cfg,'a01729dbe348@b1283aedf459')
    assert data(path)==state and schema(path)==objects

@pytest.mark.alembic_audit
def test_existing_private_billing_schema_is_adopted_without_row_changes(tmp_path):
    from sqlalchemy import create_engine
    from alembic.operations import Operations
    from alembic.migration import MigrationContext
    import importlib.util
    path=tmp_path/'existing.sqlite';migrate(path);migrate(path,'a01729dbe348')
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO invoice_issuer_profiles(identity,active) VALUES ('{}',1)")
    before=data(path);objects=schema(path)
    spec=importlib.util.spec_from_file_location('fiscal_repair','alembic/versions/a01729dbe348_fee_billing_and_fiscal_preparation.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    engine=create_engine('sqlite:///'+path.as_posix())
    with engine.begin() as conn:
        module.op=Operations(MigrationContext.configure(conn));module.upgrade()
    assert data(path)==before and schema(path)==objects
    with sqlite3.connect(path) as db:db.execute('ALTER TABLE invoice_issuer_profiles ADD COLUMN unexpected TEXT')
    before=data(path);objects=schema(path)
    with pytest.raises(RuntimeError,match='Incompatible'):
        with engine.begin() as conn:
            module.op=Operations(MigrationContext.configure(conn));module.upgrade()
    assert data(path)==before and schema(path)==objects
    engine.dispose()

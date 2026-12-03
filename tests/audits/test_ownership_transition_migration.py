"""Directed successor and unchanged historical data/DDL outside one trigger."""
import importlib.util
import pytest
from sqlalchemy import create_engine
from alembic.operations import Operations
from alembic.migration import MigrationContext
from tests.audits.test_shared_billing_repair import migrate, schema, data
from pathlib import Path

PATH=Path('alembic/versions/8ef507a2bc67_reconcile_shared_billing.py')
spec=importlib.util.spec_from_file_location('ownership_successor',PATH)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


def test_directed_successor_replaces_only_guard_and_roundtrips(tmp_path):
    path=tmp_path/'directed.sqlite';migrate(path,'7de4f691ab56')
    before=schema(path);rows=data(path)
    migrate(path,'8ef507a2bc67')
    after=schema(path)
    assert rows==data(path)
    assert [x for x in before if x[1]!=m.NAME]==[x for x in after if x[1]!=m.NAME]
    assert next(x[3] for x in after if x[1]==m.NAME)==m.normalize(m.current_sql()).replace('CREATE TRIGGER IF NOT EXISTS','CREATE TRIGGER')
    engine=create_engine('sqlite:///'+path.as_posix())
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            m.downgrade();m.upgrade()
    assert schema(path)==after and data(path)==rows
    engine.dispose()


def test_guard_replacement_rolls_back_atomically(tmp_path):
    path=tmp_path/'rollback.sqlite';migrate(path,'7de4f691ab56')
    before=schema(path);engine=create_engine('sqlite:///'+path.as_posix())
    with pytest.raises(RuntimeError,match='injected'):
        with engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                m.upgrade()
                raise RuntimeError('injected')
    assert schema(path)==before
    migrate(path,'8ef507a2bc67')
    assert len(schema(path))==len(before)
    engine.dispose()

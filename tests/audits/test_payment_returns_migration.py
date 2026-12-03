import sqlite3
from contextlib import closing
from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from tests.integration.api.test_sepa_collections import scenario, create, COLLECTION


@pytest.mark.alembic_audit
def test_returns_migration_roundtrip_preserves_existing_instructions(tmp_path,monkeypatch):
    path=tmp_path/'returns_roundtrip.db'
    monkeypatch.setenv('DATABASE_URL','sqlite:///'+path.as_posix())
    monkeypatch.setenv('ALEMBIC_REQUIRE_TEMPORARY_DATABASE','1')
    cfg=Config('alembic.ini')
    # Build synthetic instructions with current services, then copy only columns
    # belonging to the actual historical schema. No revision markers are copied.
    from tests.audits.test_shared_billing_repair import migrate
    from types import SimpleNamespace
    source=tmp_path/'current-source.sqlite';migrate(source)
    engine=create_engine('sqlite:///'+source.as_posix())
    with Session(engine,autoflush=False) as db:
        data=scenario.__wrapped__(db,tmp_path,monkeypatch,SimpleNamespace())
        batch=create(db,data)
        data[0].export(db,batch.id);data[0].present(db,batch.id)
    engine.dispose()
    command.upgrade(cfg,'bac2e4f6d893')
    with sqlite3.connect(source) as src,sqlite3.connect(path) as dst:
        from backend.database.session import register_sqlite_functions
        register_sqlite_functions(dst)
        dst.execute('PRAGMA foreign_keys=ON');dst.execute('BEGIN');dst.execute('PRAGMA defer_foreign_keys=ON')
        for (table,) in dst.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('alembic_version','sqlite_sequence')").fetchall():
            columns=[row[1] for row in dst.execute('PRAGMA table_info("'+table+'")')]
            names=','.join('"'+column+'"' for column in columns)
            rows=src.execute('SELECT '+names+' FROM "'+table+'" ORDER BY rowid').fetchall()
            existing=dst.execute('SELECT '+names+' FROM "'+table+'" ORDER BY rowid').fetchall()
            if existing:
                assert existing==rows,(table,'seed divergence')
            elif rows:
                dst.executemany('INSERT INTO "'+table+'" ('+names+') VALUES ('+','.join('?' for _ in columns)+')',rows)
        assert not dst.execute('PRAGMA foreign_key_check').fetchall()
    # Current ORM includes later administrative metadata; remove that revision
    # before auditing the original returns migration in isolation.
    command.downgrade(cfg,'a9c1e3f5b782')
    counts={}
    for operation,revision in [(command.downgrade,'f8b0d2e4a671'),(command.upgrade,'a9c1e3f5b782')]:
        operation(cfg,revision)
        with closing(sqlite3.connect(path)) as db:
            current={t:db.execute('select count(*) from '+t).fetchone()[0] for t in ('bookings','booking_charges','sepa_batches','sepa_debits','sepa_debit_charge_allocations','sepa_export_artifacts','payments')}
            if counts: assert counts==current
            counts=current
            assert db.execute('pragma quick_check').fetchone()==('ok',)
            assert not db.execute('pragma foreign_key_check').fetchall()
            assert db.execute('select status from sepa_debits').fetchone()==('presented',)
            if revision=='a9c1e3f5b782':
                assert db.execute('select return_payment_id,returned_on,cancelled_at from sepa_debits').fetchone()==(None,None,None)
                assert db.execute('select count(*) from payment_registrations').fetchone()==(0,)
    command.upgrade(cfg,'8ef507a2bc67')
    engine=create_engine('sqlite:///'+path.as_posix())
    with Session(engine,autoflush=False) as db:
        data[0].collect(db,1,[1],COLLECTION)
        data[0].return_debits(db,1,[1],COLLECTION)
    engine.dispose()
    # Exercise the original returns guard directly; later economic revisions have
    # their own earlier refusal to remove histories and are tested separately.
    import importlib.util
    from pathlib import Path
    from alembic.operations import Operations
    from alembic.migration import MigrationContext
    file=next(Path('alembic/versions').glob('a9c1e3f5b782_*.py'))
    spec=importlib.util.spec_from_file_location('returns_revision',file)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    engine=create_engine('sqlite:///'+path.as_posix())
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        with pytest.raises(RuntimeError,match='Downgrade blocked'):module.downgrade()
    engine.dispose()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('select status from sepa_debits').fetchone()==('returned',)
        assert db.execute('pragma quick_check').fetchone()==('ok',)
        assert not db.execute('pragma foreign_key_check').fetchall()

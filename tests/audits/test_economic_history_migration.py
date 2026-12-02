"""Directed migration, rollback and SQL invariants; disposable databases only."""
import importlib.util
from pathlib import Path
import json
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError,OperationalError
from tests.economic_schema import SQL,HISTORICAL
from tests.integration.api.test_audit_remediation import deposit,execute,values
from tests.unit.test_owner_settlement_service import sample,draft,service
from backend.services.settlement_document_service import SettlementDocumentService


def migration(connection):
    path=Path(__file__).resolve().parents[2]/'alembic/versions/7de4f691ab56_economic_history_and_deposits.py'
    spec=importlib.util.spec_from_file_location('isolated_migration',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    module.op=Operations(MigrationContext.configure(connection))
    return module


def test_directed_revision_and_installed_guard_inventory(db_session):
    m=migration(db_session.connection());assert m.down_revision=='6cd3e580fa45' and m.depends_on is None
    installed=set(db_session.execute(text("SELECT name FROM sqlite_master WHERE type='trigger'")).scalars())
    assert m.SQL==SQL # Frozen migration and metadata fixtures enforce identical rules.
    expected={x.split('EXISTS ',1)[1].split()[0] for x in SQL}|{x[0] for x in HISTORICAL}
    assert expected<=installed
    assert 'a01729dbe348' not in Path(m.__file__).read_text()


def test_upgrade_failure_rolls_back_all_ddl(db_session):
    engine=db_session.get_bind();db_session.close()
    with engine.begin() as conn:
        m=migration(conn);m.downgrade()
        conn.exec_driver_sql('CREATE TABLE alembic_version(version_num VARCHAR(32) PRIMARY KEY)')
        conn.exec_driver_sql("INSERT INTO alembic_version VALUES ('6cd3e580fa45')")
    with engine.connect() as conn:
        before=conn.exec_driver_sql("SELECT type,name,sql FROM sqlite_master ORDER BY name").all();conn.rollback()
        m=migration(conn);m.SQL=m.SQL+['INVALID SQL AFTER ALL DDL']
        with pytest.raises(OperationalError):m.upgrade()
        conn.rollback()
        assert conn.exec_driver_sql("SELECT type,name,sql FROM sqlite_master ORDER BY name").all()==before
        conn.rollback()
        m=migration(conn);m.upgrade();conn.exec_driver_sql("UPDATE alembic_version SET version_num='7de4f691ab56'");conn.commit()
        assert conn.exec_driver_sql('PRAGMA foreign_key_check').all()==[]
        assert conn.exec_driver_sql('PRAGMA integrity_check').scalar()=='ok'
        m.downgrade();conn.commit()
        assert conn.exec_driver_sql("SELECT count(*) FROM sqlite_master WHERE name='booking_economic_operations'").scalar()==0


def test_downgrade_refuses_economic_decisions(db_session,deposit):
    b,c,p,a=deposit;execute(db_session,b,values('retain','50',a.id))
    with pytest.raises(RuntimeError,match='Cannot remove'):migration(db_session.connection()).downgrade()
    assert BookingEconomicService().deposits(db_session,b.id)['summary']['retained']==50


from backend.services.booking_economic_service import BookingEconomicService


def test_sql_protects_closed_settlement_and_pdf(db_session,sample,tmp_path):
    item=draft(db_session,sample);service.close(db_session,item.id,item.fingerprint)
    before=json.dumps(item.snapshot,sort_keys=True)
    documents=SettlementDocumentService(tmp_path/'pdf-history')
    document=documents.generate(db_session,item.id)
    files={p.name:p.read_bytes() for p in (tmp_path/'pdf-history').rglob('*') if p.is_file()}
    for sql in [f"UPDATE owner_settlements SET status='draft' WHERE id={item.id}",f'DELETE FROM owner_settlements WHERE id={item.id}',f'UPDATE owner_settlement_lines SET amount=0 WHERE settlement_id={item.id}',f'DELETE FROM owner_settlement_lines WHERE settlement_id={item.id}']:
        with pytest.raises(IntegrityError):db_session.execute(text(sql));db_session.commit()
        db_session.rollback()
    db_session.refresh(item)
    assert json.dumps(item.snapshot,sort_keys=True)==before
    assert files=={p.name:p.read_bytes() for p in (tmp_path/'pdf-history').rglob('*') if p.is_file()}

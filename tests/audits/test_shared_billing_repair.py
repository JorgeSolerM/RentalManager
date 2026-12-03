"""Real Alembic histories and exact SQLite oracles; never production writes."""
import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import pytest
from sqlalchemy import create_engine
from backend.database.shared_billing_schema_v1 import ensure, TABLES, FISCAL_TABLES

ROOT=Path(__file__).resolve().parents[2]
LATEST='8ef507a2bc67'
COMMON='70a1b2c3d4e5'

def migrate(path, revision=LATEST, root=ROOT, success=True):
    env=os.environ.copy()
    env.update(DATABASE_URL='sqlite:///'+path.as_posix(),ALEMBIC_REQUIRE_TEMPORARY_DATABASE='1',PYTHONUTF8='1')
    result=subprocess.run([sys.executable,'-m','alembic','upgrade',revision],cwd=root,env=env,capture_output=True,text=True)
    if success:assert result.returncode==0,result.stderr
    else:assert result.returncode!=0
    return result

def schema(path, exclude=()):
    """Semantic table constraints: SQLite/Alembic may reorder independent FKs."""
    import re
    def canonical(kind, sql):
        sql=' '.join((sql or '').split())
        if kind!='table':return sql
        # SQLAlchemy batch recreation quotes identifiers and may reorder constraints.
        sql=re.sub(r'"([A-Za-z_][A-Za-z_0-9]*)"',r'\1',sql)
        first=sql.find('(')
        if first<0:return sql
        parts=[];depth=0;quoted=False;begin=first+1
        for i in range(begin,len(sql)-1):
            c=sql[i]
            if c=="'":quoted=not quoted
            if quoted:continue
            if c=='(':depth+=1
            elif c==')':depth-=1
            elif c==',' and depth==0:parts.append(sql[begin:i].strip());begin=i+1
        parts.append(sql[begin:-1].strip())
        # Multiple independent inline CHECK constraints can be emitted in either order.
        parts=[' CONSTRAINT '.join([pieces[0]]+sorted(pieces[1:])) if len(pieces)>2 else part for part in parts for pieces in [part.split(' CONSTRAINT ')]]
        return sql[:first]+'('+','.join(sorted(parts))+')'
    with sqlite3.connect(path) as db:
        assert db.execute('pragma quick_check').fetchall()==[('ok',)]
        assert db.execute('pragma foreign_key_check').fetchall()==[]
        return [(kind,name,table,canonical(kind,sql)) for kind,name,table,sql in db.execute('select type,name,tbl_name,sql from sqlite_master order by type,name') if table not in exclude]

def data(path):
    with sqlite3.connect(path) as db:
        return {name:hashlib.sha256(repr(db.execute('select * from "'+name+'" order by rowid').fetchall()).encode()).hexdigest() for name, in db.execute("select name from sqlite_master where type='table' and name!='alembic_version'")}

@pytest.fixture(scope='module')
def fresh(tmp_path_factory):
    path=tmp_path_factory.mktemp('economic-new')/'new.sqlite'
    migrate(path)
    return path

def test_fresh_core_has_no_fiscal_extension_and_no_duplicate_guards(fresh):
    with sqlite3.connect(fresh) as db:
        tables={x[0] for x in db.execute("select name from sqlite_master where type='table'")}
        assert set(TABLES)<=tables and not tables.intersection(FISCAL_TABLES)
        assert db.execute('select version_num from alembic_version').fetchall()==[(LATEST,)]
        assert dict(db.execute("select type,count(*) from sqlite_master where type in ('table','index','trigger') group by type"))=={'table':83,'index':179,'trigger':167}
        for name in ['a01_issued_insert_management_fee_invoice_lines','a01_issued_insert_management_fee_invoice_sources','a01_used_series_delete','transfer_incident_blocks_compensation']:
            assert db.execute('select count(*) from sqlite_master where name=?',(name,)).fetchone()==(1,)

@pytest.mark.parametrize('revision',['4ab1c368de23','6cd3e580fa45',COMMON,'7de4f691ab56'])
def test_update_from_previous_economic_revisions_matches_fresh(tmp_path,fresh,revision):
    path=tmp_path/'previous.sqlite';migrate(path,revision);before=data(path)
    migrate(path)
    assert all(data(path)[k]==v for k,v in before.items())
    assert schema(path)==schema(fresh)

def test_deployed_copy_conserves_all_data_and_objects(tmp_path,fresh):
    source=ROOT/'data/RentalManager.db'
    assert source.is_file(),'Provide a private consistent production copy in candidate/data.'
    path=tmp_path/'private-copy.sqlite'
    with sqlite3.connect('file:'+source.as_posix()+'?mode=ro',uri=True) as src,sqlite3.connect(path) as dst:src.backup(dst)
    before=data(path);old=schema(path);migrate(path)
    assert data(path)==before
    assert_only_ownership_guard_changed(old,schema(path))
    assert schema(path,FISCAL_TABLES)==schema(fresh)

def test_historical_fiscal_installation_reaches_same_schema_as_future_extension(tmp_path,fresh):
    legacy=ROOT.parent/'baseline'
    assert legacy.is_dir(),'Provide the archived pre-repair source for historical migration tests.'
    old=tmp_path/'historical-fiscal.sqlite';migrate(old,'a01729dbe348',legacy)
    before=data(old);migrate(old)
    assert all(data(old)[k]==v for k,v in before.items())
    future=tmp_path/'future-fiscal.sqlite'
    with sqlite3.connect(fresh) as src,sqlite3.connect(future) as dst:src.backup(dst)
    migrate(future,'a01729dbe348')
    assert schema(old)==schema(future)
    with sqlite3.connect(old) as db:
        assert set(db.execute('select version_num from alembic_version'))=={('a01729dbe348',),(LATEST,)}

@pytest.mark.parametrize('mode',['partial','incompatible'])
def test_invalid_existing_core_rejected_without_mutation(tmp_path,mode):
    path=tmp_path/'invalid.sqlite'
    migrate(path,'6cd3e580fa45' if mode=='partial' else COMMON)
    with sqlite3.connect(path) as db:
        if mode=='partial':db.execute('CREATE TABLE fee_compensation_runs(request_key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL)')
        else:db.execute('ALTER TABLE fee_tax_configurations ADD COLUMN unexpected TEXT')
    before=schema(path);values=data(path)
    migrate(path,success=False)
    assert schema(path)==before and data(path)==values

def test_rerun_is_noop(fresh):
    before=schema(fresh);values=data(fresh);migrate(fresh)
    assert schema(fresh)==before and data(fresh)==values

def test_core_creation_rolls_back_after_injected_failure(tmp_path):
    path=tmp_path/'rollback.sqlite';migrate(path,'6cd3e580fa45');before=schema(path)
    engine=create_engine('sqlite:///'+path.as_posix())
    with pytest.raises(RuntimeError,match='injected'):
        with engine.begin() as conn:
            ensure(conn)
            raise RuntimeError('injected after complete shared DDL')
    assert schema(path)==before
    migrate(path);schema(path)
    engine.dispose()


def test_reconciliation_preserves_synthetic_billing_and_compensations(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from sqlalchemy.orm import Session
    from tests.unit.test_owner_settlement_service import sample
    from tests.unit.test_fee_compensation_service import setup_sources, apply
    from backend.models.fee_billing import InvoiceIssuerProfile, InvoiceSeries, ManagementFeeInvoice
    from datetime import date
    from uuid import uuid4
    path=tmp_path/'representative.sqlite';migrate(path,'7de4f691ab56')
    engine=create_engine('sqlite:///'+path.as_posix())
    with Session(engine) as db:
        example=sample.__wrapped__(db,monkeypatch,SimpleNamespace())
        settlement,fund,obligations=setup_sources(db,example)
        applications=apply(db,settlement,fund)
        assert sum(x.amount for x in applications)==300
        issuer=InvoiceIssuerProfile(identity={'synthetic':True});db.add(issuer);db.flush()
        series=InvoiceSeries(issuer_id=issuer.id,prefix='SYNTHETIC');db.add(series);db.flush()
        invoice=ManagementFeeInvoice(settlement_id=settlement.id,owner_id=settlement.owner_id,issuer_id=issuer.id,series_id=series.id,status='draft',issue_date=date(2026,9,30),snapshot={'synthetic':True},fingerprint='f'*64,request_key=str(uuid4()),document_type='ordinary')
        db.add(invoice);db.commit()
    engine.dispose()
    before=data(path);objects=schema(path);migrate(path)
    assert data(path)==before
    assert_only_ownership_guard_changed(objects,schema(path))
    with sqlite3.connect(path) as db:
        assert db.execute('select sum(amount) from fee_compensations').fetchone()==(300,)
        assert db.execute('select sum(amount) from fee_obligations').fetchone()==(560,)
        assert db.execute('select count(*) from management_fee_invoices').fetchone()==(1,)
        with pytest.raises(sqlite3.IntegrityError):db.execute('delete from fee_compensations')


def assert_only_ownership_guard_changed(before, after):
    import importlib.util
    path=ROOT/'alembic/versions/8ef507a2bc67_reconcile_shared_billing.py'
    spec=importlib.util.spec_from_file_location('reconciliation_guard',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    assert [r for r in before if r[1]!=module.NAME]==[r for r in after if r[1]!=module.NAME]
    actual=next(r[3] for r in after if r[1]==module.NAME)
    assert module.normalize(actual)==module.normalize(module.current_sql())

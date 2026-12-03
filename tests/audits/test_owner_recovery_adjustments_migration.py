from pathlib import Path
import importlib.util
import pytest
from sqlalchemy import MetaData, create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic import command
from alembic.config import Config
from backend.database.base import Base
from tests.unit.test_owner_recovery_adjustments import sample, paid, setup, confirm, application_values, recover, decision, apply_decision, balances


def migration(revision):
    path=next(Path('alembic/versions').glob(revision+'*.py'))
    spec=importlib.util.spec_from_file_location('migration_'+revision,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def test_directed_migration_preserves_existing_history_and_reversal(tmp_path, monkeypatch, request):
    from datetime import date,datetime
    from backend.models.owner import Owner
    from backend.models.owner_settlement import OwnerSettlement
    database=tmp_path/'pre44-synthetic.db';engine=create_engine('sqlite:///'+database.as_posix())
    monkeypatch.setenv('DATABASE_URL','sqlite:///'+database.as_posix())
    monkeypatch.setenv('ALEMBIC_REQUIRE_TEMPORARY_DATABASE','1')
    command.upgrade(Config('alembic.ini'),'5bc2d479ef34')
    metadata=MetaData();metadata.reflect(bind=engine)
    metadata.remove(metadata.tables['alembic_version'])
    previous=migration('5bc2d479ef34');current=migration('6cd3e580fa45')
    assert current.down_revision=='5bc2d479ef34' and current.depends_on is None
    with engine.begin() as c:
        c.execute(Owner.__table__.insert().values(id=901,legal_name='Preserved synthetic'))
        c.execute(OwnerSettlement.__table__.insert().values(id=901,owner_id=901,period_start=date(2025,1,1),period_end=date(2025,2,1),status='closed',closed_at=datetime(2025,2,1),selection={},snapshot={'totals':{'payout_due':'125'}},fingerprint='synthetic',request_key='synthetic'))
        before={t.name:c.execute(t.select()).fetchall() for t in metadata.sorted_tables}
    monkeypatch.setenv('DATABASE_URL','sqlite:///'+database.as_posix());monkeypatch.setenv('ALEMBIC_REQUIRE_TEMPORARY_DATABASE','1')
    command.upgrade(Config('alembic.ini'),'6cd3e580fa45')
    with engine.begin() as c:
        assert c.execute(text('SELECT version_num FROM alembic_version')).scalar()=='6cd3e580fa45'
        assert before=={t.name:c.execute(t.select()).fetchall() for t in metadata.sorted_tables}
        with Operations.context(MigrationContext.configure(c)):
            current.downgrade();current.upgrade()
        for name,sql in previous.TRIGGERS.items():
            if name!='loss_comp_application_limit':assert c.execute(text('SELECT sql FROM sqlite_master WHERE name=:n'),{'n':name}).scalar()==sql
        assert c.execute(text('PRAGMA integrity_check')).fetchall()==[('ok',)]
        assert not c.execute(text('PRAGMA foreign_key_check')).fetchall()
    # Current services require the subsequent schema; historical roundtrip is above.
    command.upgrade(Config('alembic.ini'),'8ef507a2bc67')
    with Session(engine) as db:
        data=sample.__wrapped__(db,monkeypatch,request);s,p,bank=paid.__wrapped__(db,data)
        i,loss,a=setup(db,s,p);app=confirm(db,i,application_values(s,a))
        r=recover(db,i,bank,amount='70')
        row=apply_decision(db,i,decision(s,r,loss,reversals={str(app.id):'10'}))
        assert balances.summary(db,s)['compensated']==30
        for sql in ('UPDATE owner_recovery_adjustments SET amount=1','DELETE FROM owner_recovery_adjustments'):
            with pytest.raises(IntegrityError):db.execute(text(sql))
            db.rollback()
        columns=[c.name for c in row.__table__.columns if c.name!='id']
        for overrides in ({'request_key':"'duplicate'"},{'request_key':"'bad-owner'",'owner_id':'901'}, {'request_key':"'bad-reversal'",'amount':'0.01','reversals':"'{\"999999\":\"1\"}'"}):
            expressions=[overrides.get(c,c) for c in columns]
            with pytest.raises(IntegrityError):db.execute(text('INSERT INTO owner_recovery_adjustments ('+','.join(columns)+') SELECT '+','.join(expressions)+' FROM owner_recovery_adjustments'))
            db.rollback()
        cols=[r[1] for r in db.execute(text('PRAGMA table_info(owner_loss_compensation_applications)')) if r[1]!='id']
        expr=["'exceeds-residual'" if c=='request_key' else '0.01' if c=='amount' else c for c in cols]
        with pytest.raises(IntegrityError):db.execute(text('INSERT INTO owner_loss_compensation_applications ('+','.join(cols)+') SELECT '+','.join(expr)+' FROM owner_loss_compensation_applications'))
        db.rollback()
    with engine.begin() as c:
        with Operations.context(MigrationContext.configure(c)):
            with pytest.raises(RuntimeError):current.downgrade()
        assert c.execute(text('PRAGMA integrity_check')).fetchall()==[('ok',)] and not c.execute(text('PRAGMA foreign_key_check')).fetchall()
    engine.dispose()

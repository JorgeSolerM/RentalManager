import asyncio
import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.core.operational_diagnostics import OperationalMiddleware
from backend.core.operational_logging import EventSink, safe_fields


class Sink:
    def __init__(self): self.rows = []
    def emit(self, event, **fields): self.rows.append({'event': event, **safe_fields(fields)})


def database(path):
    with sqlite3.connect(path) as db: db.execute('create table locations(status text)')
    return path


def test_available_readonly_timings(tmp_path):
    db = database(tmp_path/'private.sqlite'); before = db.read_bytes(); sink = Sink()
    m = OperationalMiddleware(None, sink=sink, database_path=db, cache_path=db)
    assert asyncio.run(m.ready('a'*32))
    row = next(x for x in sink.rows if x['event']=='dependency_probe')
    assert row['ready'] and row['dependency']=='map_cache'
    assert row['dispatch_ms']>=0 and row['connect_ms']>=0 and row['database_ms']>=0
    assert row['dependency_timeout_ms']==350 and len(row['probe_id'])==32
    assert db.read_bytes()==before


def test_busy_and_recovery(tmp_path):
    db = database(tmp_path/'private.sqlite'); sink = Sink()
    m = OperationalMiddleware(None, sink=sink, database_path=db)
    with sqlite3.connect(db) as lock:
        lock.execute('begin exclusive')
        assert not asyncio.run(m.ready('a'*32))
    row = next(x for x in sink.rows if x['event']=='dependency_probe')
    assert row['failure']=='sqlite_busy' and row['sqlite_code']==sqlite3.SQLITE_BUSY
    assert row['dependency']=='database' and row['phase'] in {'configure','query'}
    assert row['exception_type']=='OperationalError' and row['duration_ms']>=300
    time.sleep(1.05)
    assert asyncio.run(m.ready('b'*32))


def test_missing_cache(tmp_path):
    db = database(tmp_path/'ok.sqlite'); sink = Sink()
    m = OperationalMiddleware(None,sink=sink,database_path=db,cache_path=tmp_path/'SECRET-TOKEN.sqlite')
    assert not asyncio.run(m.ready())
    row = next(x for x in sink.rows if x['event']=='dependency_probe')
    assert row['dependency']=='map_cache' and row['phase']=='connect'
    assert row['sqlite_code']==sqlite3.SQLITE_CANTOPEN
    assert 'SECRET' not in json.dumps(sink.rows)


def test_query_deadline(tmp_path,monkeypatch):
    db = database(tmp_path/'db.sqlite'); original = sqlite3.connect
    class Wrapper:
        def __init__(self,*args,**kw): self.db=original(*args,**kw)
        def execute(self,sql):
            if sql.startswith('SELECT name'):
                return self.db.execute('WITH RECURSIVE n(x) AS (VALUES(0) UNION ALL SELECT x+1 FROM n WHERE x<100000000) SELECT sum(x) FROM n')
            return self.db.execute(sql)
        def set_progress_handler(self,*args): return self.db.set_progress_handler(*args)
        def close(self): self.db.close()
    monkeypatch.setattr(sqlite3,'connect',Wrapper)
    sink=Sink(); m=OperationalMiddleware(None,sink=sink,database_path=db)
    assert not asyncio.run(m.ready())
    row=next(x for x in sink.rows if x['event']=='dependency_probe')
    assert row['failure']=='sqlite_interrupt' and row['progress_expired']
    assert row['phase']=='query' and row['sqlite_code']==sqlite3.SQLITE_INTERRUPT


def test_concurrent_timeout_single_probe_recovery(tmp_path):
    entered=threading.Event(); release=threading.Event(); calls=[]; sink=Sink()
    def probe(): calls.append(1); entered.set(); release.wait(3); return True
    m=OperationalMiddleware(None,sink=sink,database_path=tmp_path/'unused',probe=probe,readiness_timeout=.03)
    async def scenario():
        assert await asyncio.gather(*(m.ready(format(i,'032x')) for i in range(8)))==[False]*8
        assert entered.is_set() and len(calls)==1
        failures=[x for x in sink.rows if x.get('failure')=='await_timeout']
        assert len(failures)==8 and len({x['probe_id'] for x in failures})==1
        assert all(x['deadline_ms']==30 and x['exception_type']=='TimeoutError' for x in failures)
        release.set(); await asyncio.sleep(.05)
        assert await m.ready('f'*32)
        assert len(calls)==1
    try: asyncio.run(scenario())
    finally: release.set()


def test_executor_dispatch_delay(tmp_path):
    entered=threading.Event(); release=threading.Event(); sink=Sink()
    def occupied(): entered.set(); release.wait(3)
    async def scenario():
        loop=asyncio.get_running_loop(); loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        busy=loop.run_in_executor(None,occupied)
        while not entered.is_set(): await asyncio.sleep(.001)
        m=OperationalMiddleware(None,sink=sink,database_path=tmp_path/'unused',probe=lambda:True,readiness_timeout=.02)
        assert not await m.ready()
        failure=next(x for x in sink.rows if x.get('failure')=='await_timeout')
        assert failure['phase']=='dispatch' and failure['dependency']=='probe'
        release.set(); await busy; await asyncio.sleep(.03)
        assert await m.ready()
    try: asyncio.run(scenario())
    finally: release.set()


def test_bounded_cpu_work(tmp_path):
    # 150 ms in one isolated worker; no machine-wide stress or production app.
    sink=Sink()
    def cpu():
        end=time.perf_counter()+.15; n=1
        while time.perf_counter()<end: n=(n*31+1)%1000003
        return True
    m=OperationalMiddleware(None,sink=sink,database_path=tmp_path/'unused',probe=cpu,readiness_timeout=.01)
    async def scenario():
        assert not await m.ready()
        await asyncio.sleep(.2)
        assert await m.ready()
    asyncio.run(scenario())
    failure=next(x for x in sink.rows if x.get('failure')=='await_timeout')
    assert failure['phase']=='probe' and failure['wait_ms']>=10


@pytest.mark.parametrize('error',[ValueError('SECRET'),PermissionError('SECRET'),RuntimeError('SECRET')])
def test_exception_types(tmp_path,error):
    def probe(): raise error
    sink=Sink(); m=OperationalMiddleware(None,sink=sink,database_path=tmp_path/'unused',probe=probe)
    assert not asyncio.run(m.ready())
    row=next(x for x in sink.rows if x['event']=='dependency_probe')
    assert row['exception_type']==type(error).__name__ and row['failure']=='exception'
    assert 'SECRET' not in json.dumps(sink.rows)


def test_http_disk_correlation_privacy(tmp_path):
    sink=EventSink(tmp_path/'logs','admin'); app=FastAPI()
    app.add_middleware(OperationalMiddleware,sink=sink,database_path=tmp_path/'SECRET.sqlite')
    with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',1)) as client:
        response=client.get('/_ops/ready?token=SECRET',headers={'Cookie':'SECRET','X-Request-ID':'SECRET'})
        assert response.status_code==503 and response.json()=={'status':'unavailable'}
        assert response.headers['cache-control']=='no-store'
        request_id=response.headers['x-request-id']
        assert client.get('/_ops/ready',headers={'X-Forwarded-For':'127.0.0.1'}).status_code==404
    assert sink.flush(); sink.close()
    raw=(tmp_path/'logs/admin.jsonl').read_text()
    assert 'SECRET' not in raw and str(tmp_path) not in raw
    rows=[json.loads(x) for x in raw.splitlines()]
    wait=next(x for x in rows if x['event']=='dependency_wait')
    probe=next(x for x in rows if x['event']=='dependency_probe')
    assert wait['request_id']==request_id and wait['probe_id']==probe['probe_id']
    assert probe['pid']>0 and probe['utc']


def test_closed_taxonomy():
    value=safe_fields({'dependency':'SECRET','phase':'SECRET','exception_type':'SECRET','failure':'SECRET',
                      'probe_id':'SECRET','sqlite_code':'SECRET','query':'SECRET','path':'SECRET'})
    assert value==dict(dependency='other',phase='other',exception_type='other',failure='other')

import asyncio
import json
import sqlite3
import threading
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.core import operational_diagnostics as diagnostics
from backend.core.operational_logging import safe_fields


class Sink:
    def __init__(self): self.rows = []
    def emit(self, event, **fields): self.rows.append({'event': event, **safe_fields(fields)})


@pytest.fixture
def clock(monkeypatch):
    clock = SimpleNamespace(value=100.0)
    monkeypatch.setattr(diagnostics, 'time', SimpleNamespace(monotonic=lambda: clock.value))
    return clock


@pytest.mark.parametrize('first', [True, False])
def test_completed_result_expires_at_original_ttl(clock, first, tmp_path):
    calls = []
    def probe():
        calls.append(1)
        return first if len(calls)==1 else not first
    sink = Sink()
    m = diagnostics.OperationalMiddleware(None, sink=sink, database_path=tmp_path/'unused', probe=probe)
    async def scenario():
        assert await m.ready() is first
        clock.value += .999
        assert await m.ready() is first
        assert len(calls)==1
        clock.value = 101.0
        assert await m.ready() is not first
        assert len(calls)==2
    asyncio.run(scenario())
    assert any(x.get('phase')=='cached' for x in sink.rows)
    assert any(x.get('phase')=='expired' and x['result_age_ms']==1000 for x in sink.rows)


def test_http_interrupt_timeout_expiry_recovery(clock, tmp_path):
    # Actual SQLite error 9, then a completed failed task retained after timeout.
    dbpath = tmp_path/'synthetic.sqlite'
    with sqlite3.connect(dbpath) as db: db.execute('create table sentinel(id integer)')
    release = threading.Event(); completed = threading.Event(); calls = []; codes = []
    def probe():
        calls.append(1)
        if len(calls)==1:
            try:
                with sqlite3.connect(dbpath) as db:
                    db.set_progress_handler(lambda: 1, 1)
                    db.execute('SELECT name FROM sqlite_master LIMIT 1').fetchone()
            except sqlite3.OperationalError as error:
                codes.append(error.sqlite_errorcode)
                release.wait(3)
                completed.set()
                raise
        return diagnostics.read_dependencies(dbpath)
    sink = Sink(); app = FastAPI()
    middleware=diagnostics.OperationalMiddleware(app, sink=sink, database_path=dbpath,
                       probe=probe, readiness_timeout=.02)
    try:
        with TestClient(middleware,base_url='http://127.0.0.1',client=('127.0.0.1',1)) as client:
            assert client.get('/_ops/ready').status_code==503
            release.set(); assert completed.wait(1)
            # Wait for worker completion without making a second readiness request.
            import time
            until=time.monotonic()+1
            while middleware.pending is None or not middleware.pending.done():
                assert time.monotonic()<until
                time.sleep(.005)
            clock.value += 2
            response = client.get('/_ops/ready')
            assert response.status_code==200 and response.json()=={'status':'ok'}
            assert response.headers['cache-control']=='no-store'
    finally: release.set()
    assert codes==[sqlite3.SQLITE_INTERRUPT] and len(calls)==2
    assert any(x.get('sqlite_code')==9 and x.get('failure')=='sqlite_interrupt' for x in sink.rows)
    assert any(x.get('failure')=='await_timeout' for x in sink.rows)
    assert any(x.get('phase')=='expired' for x in sink.rows)
    assert str(tmp_path) not in json.dumps(sink.rows)


@pytest.mark.parametrize('first', [True, False])
def test_expired_result_concurrent_requests_single_flight(clock, first, tmp_path):
    calls = []; release = threading.Event(); entered = threading.Event()
    def probe():
        calls.append(1)
        if len(calls)==1: return first
        entered.set(); release.wait(3)
        return not first
    m = diagnostics.OperationalMiddleware(None,sink=Sink(),database_path=tmp_path/'unused',probe=probe)
    async def scenario():
        assert await m.ready() is first
        clock.value += 2
        requests=[asyncio.create_task(m.ready()) for _ in range(32)]
        while not entered.is_set(): await asyncio.sleep(.001)
        assert len(calls)==2
        release.set()
        assert await asyncio.gather(*requests)==[not first]*32
        assert len(calls)==2
    try: asyncio.run(scenario())
    finally: release.set()


@pytest.mark.parametrize('old_ready', [True, False])
def test_delayed_old_waiter_cannot_overwrite_new_result(clock, monkeypatch, old_ready, tmp_path):
    calls = []; sink = Sink()
    def probe(): calls.append(1); return old_ready if len(calls)==1 else not old_ready
    async def scenario():
        old_blocked = asyncio.Event(); release = asyncio.Event(); waits=[]
        async def delayed_wait(awaitable, timeout):
            waits.append(1); first=len(waits)==1
            result=await asyncio.wait_for(awaitable, timeout)
            if first: old_blocked.set(); await release.wait()
            return result
        monkeypatch.setattr(diagnostics, 'asyncio', SimpleNamespace(create_task=asyncio.create_task,
            to_thread=asyncio.to_thread, shield=asyncio.shield, wait_for=delayed_wait,
            TimeoutError=asyncio.TimeoutError))
        m=diagnostics.OperationalMiddleware(None,sink=sink,database_path=tmp_path/'unused',probe=probe)
        old_waiter=asyncio.create_task(m.ready())
        await old_blocked.wait()
        clock.value += 2
        assert await m.ready() is not old_ready
        newest=m.pending
        release.set()
        assert await old_waiter is False  # Expired success also fails closed; no retry.
        assert m.pending is newest
        assert await m.ready() is not old_ready
        assert len(calls)==2
    asyncio.run(scenario())


def test_real_unavailable_dependency_remains_503_after_expiry(clock,tmp_path):
    sink=Sink(); app=FastAPI()
    app.add_middleware(diagnostics.OperationalMiddleware,sink=sink,database_path=tmp_path/'SECRET-missing.sqlite')
    with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',1)) as client:
        assert client.get('/_ops/ready').status_code==503
        clock.value += 2
        assert client.get('/_ops/ready').status_code==503
        assert client.get('/_ops/ready',headers={'X-Forwarded-For':'127.0.0.1'}).status_code==404
    probes=[x for x in sink.rows if x['event']=='dependency_probe']
    assert len(probes)==2 and all(x['sqlite_code']==sqlite3.SQLITE_CANTOPEN for x in probes)
    assert len({x['probe_id'] for x in probes})==2 and 'SECRET' not in json.dumps(sink.rows)


def test_inflight_probe_never_replaced_on_cache_age(clock,tmp_path):
    release=threading.Event();calls=[]
    def probe(): calls.append(1);release.wait(3);return True
    m=diagnostics.OperationalMiddleware(None,sink=Sink(),database_path=tmp_path/'unused',probe=probe,readiness_timeout=.01)
    async def scenario():
        assert not await m.ready()
        original=m.pending
        clock.value += 50
        assert not await m.ready()
        assert m.pending is original and len(calls)==1
        release.set();await original
        assert await m.ready()
    try:asyncio.run(scenario())
    finally:release.set()

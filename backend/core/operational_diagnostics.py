"""Local-only health and opt-in ASGI request diagnostics. No business writes."""
import asyncio
from contextlib import closing
import ipaddress
import os
from pathlib import Path
import sqlite3
import time
import threading
from urllib.parse import urlsplit
import uuid

from starlette.responses import JSONResponse

from backend.core.operational_logging import configured_sink, normalized_route, error_kind


def local_request(scope):
    try:
        if not ipaddress.ip_address(scope['client'][0]).is_loopback: return False
        headers = scope.get('headers', [])
        # Never allow reverse-proxy requests, even with forged loopback forwarding.
        if any(k.lower() in {b'forwarded', b'x-forwarded-for', b'x-forwarded-host', b'x-forwarded-proto'} for k,v in headers):
            return False
        hosts = [v.decode('ascii') for k,v in headers if k.lower()==b'host']
        return len(hosts)==1 and urlsplit('//'+hosts[0]).hostname in {'localhost','127.0.0.1','::1'}
    except (ValueError, KeyError, TypeError, UnicodeError):
        return False


class ProbeTrace:
    """One bounded, private snapshot shared by the worker and its async waiters."""
    def __init__(self):
        self.lock = threading.Lock()
        self.started = self.phase_started = time.monotonic()
        self.data = {'probe_id': uuid.uuid4().hex, 'dependency': 'probe',
                     'phase': 'dispatch', 'dependency_timeout_ms': 350}

    def deadline_expired(self):
        with self.lock:
            self.data['progress_expired'] = True
        return 1

    def phase(self, dependency, phase):
        with self.lock:
            now = time.monotonic()
            old = self.data['phase']
            if old in {'connect', 'configure', 'query', 'close'}:
                self.data[old+'_ms'] = (now-self.phase_started)*1000
            if dependency != self.data['dependency']:
                if self.data['dependency'] in {'database', 'map_cache'}:
                    self.data[self.data['dependency']+'_ms'] = (now-self.data['dependency_started'])*1000
                for key in ('connect_ms', 'configure_ms', 'query_ms', 'close_ms'):
                    self.data.pop(key, None)
                self.data['dependency_started'] = now
            if old == 'dispatch':
                self.data['dispatch_ms'] = (now-self.started)*1000
            self.data.update(dependency=dependency, phase=phase)
            self.phase_started = now

    def snapshot(self):
        with self.lock:
            now = time.monotonic()
            result = dict(self.data)
            dependency_started = result.pop('dependency_started', now)
            result.update(duration_ms=(now-self.started)*1000,
                          phase_ms=(now-self.phase_started)*1000,
                          dependency_ms=(now-dependency_started)*1000)
            return result


def probe_error(error):
    code = getattr(error, 'sqlite_errorcode', None)
    primary = code & 255 if type(code) is int else None
    failure = ('sqlite_busy' if primary == sqlite3.SQLITE_BUSY else
               'sqlite_locked' if primary == sqlite3.SQLITE_LOCKED else
               'sqlite_interrupt' if primary == sqlite3.SQLITE_INTERRUPT else 'exception')
    result = {'failure': failure, 'exception_type': type(error).__name__}
    if type(code) is int: result['sqlite_code'] = code
    return result


def read_dependencies(database_path, cache_path=None, timeout=.35, trace=None):
    """Same bounded read-only queries; diagnostics never include paths or SQL."""
    if trace:
        with trace.lock: trace.data['dependency_timeout_ms'] = timeout*1000
    for name, path, sql in (('database', database_path, 'SELECT name FROM sqlite_master LIMIT 1'),
                            ('map_cache', cache_path, 'SELECT status FROM locations LIMIT 1')):
        if path is None: continue
        deadline = time.monotonic()+timeout
        if trace: trace.phase(name, 'connect')
        with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True, timeout=timeout)) as db:
            if trace: trace.phase(name, 'configure')
            db.execute('PRAGMA query_only=ON')
            db.set_progress_handler(lambda: (trace.deadline_expired() if trace else 1) if time.monotonic()>deadline else 0, 100)
            if trace: trace.phase(name, 'query')
            db.execute(sql).fetchone()
            if trace: trace.phase(name, 'close')
    return True


class OperationalMiddleware:
    def __init__(self, app, *, sink, database_path, cache_path=None, probe=None, readiness_timeout=1):
        self.app, self.sink = app, sink
        self.database_path, self.cache_path = database_path, cache_path
        self.probe = probe
        self.pending_trace = None
        self.readiness_timeout = readiness_timeout
        self.pending = None

    async def ready(self, request_id=None):
        started = time.monotonic()
        # Cache the completed task itself, dated by worker completion. A waiter
        # never republishes its result into shared state after another check starts.
        if self.pending is not None and self.pending.done():
            ready, completed_at = self.pending.result()
            age_ms = (time.monotonic()-completed_at)*1000
            trace = self.pending_trace
            if age_ms < 1000:
                if self.sink:
                    self.sink.emit('dependency_wait', request_id=request_id,
                        probe_id=trace.data['probe_id'], ready=ready, phase='cached',
                        duration_ms=0, result_age_ms=age_ms)
                return ready
            if self.sink:
                self.sink.emit('dependency_wait', request_id=request_id,
                    probe_id=trace.data['probe_id'], ready=ready, phase='expired',
                    failure='result_expired', result_age_ms=age_ms)
            self.pending = None
        if self.pending is None:
            trace = ProbeTrace()
            self.pending_trace = trace
            def worker():
                trace.phase('probe', 'probe')
                try:
                    result = bool(self.probe() if self.probe else read_dependencies(
                        self.database_path, self.cache_path, trace=trace))
                except Exception as error:
                    if self.sink:
                        self.sink.emit('dependency_probe', **trace.snapshot(), ready=False,
                                       **probe_error(error))
                    return False, time.monotonic()
                else:
                    # Snapshot includes the last dependency and partial timings.
                    if self.sink:
                        self.sink.emit('dependency_probe', **trace.snapshot(), ready=result,
                                       failure='none' if result else 'probe_false')
                    return result, time.monotonic()
            async def run():
                try: return await asyncio.to_thread(worker)
                except Exception as error:
                    if self.sink:
                        self.sink.emit('dependency_probe', **trace.snapshot(), ready=False, **probe_error(error))
                    return False, time.monotonic()
            self.pending = asyncio.create_task(run())
        task, trace = self.pending, self.pending_trace
        try:
            ready, completed_at = await asyncio.wait_for(asyncio.shield(task),timeout=self.readiness_timeout)
            age_ms = (time.monotonic()-completed_at)*1000
            # No retry inside a request, even if its waiter was delayed for a full TTL.
            expired = age_ms >= 1000
            if self.sink:
                self.sink.emit('dependency_wait', request_id=request_id, probe_id=trace.data['probe_id'],
                    ready=False if expired else ready, phase='expired' if expired else 'completed',
                    failure='result_expired' if expired else 'none', result_age_ms=age_ms,
                    duration_ms=(time.monotonic()-started)*1000, deadline_ms=self.readiness_timeout*1000)
            return False if expired else ready
        except asyncio.TimeoutError:
            # Keep one in-flight probe; repeated requests cannot create unbounded workers.
            if self.sink:
                self.sink.emit('dependency_wait', **trace.snapshot(), request_id=request_id,
                    ready=False, failure='await_timeout', exception_type='TimeoutError',
                    wait_ms=(time.monotonic()-started)*1000, deadline_ms=self.readiness_timeout*1000)
            return False

    async def __call__(self, scope, receive, send):
        if scope['type']!='http': return await self.app(scope, receive, send)
        if scope.get('path','').startswith('/_ops/'):
            path = scope['path']
            if not local_request(scope) or path not in {'/_ops/live','/_ops/ready','/_ops/logging'}:
                return await JSONResponse({'detail':'Not Found'},status_code=404)(scope,receive,send)
            if scope['method'] not in {'GET','HEAD'}:
                return await JSONResponse({'detail':'Method Not Allowed'},status_code=405)(scope,receive,send)
            if path == '/_ops/logging':
                info = {'enabled': self.sink is not None}
                if self.sink:
                    info.update(dropped=self.sink.dropped, write_failures=self.sink.write_failures,
                                queued=self.sink.queue.qsize())
                return await JSONResponse(info, headers={'Cache-Control':'no-store','X-Robots-Tag':'noindex'})(scope,receive,send)
            request_id = uuid.uuid4().hex
            ready = True if path=='/_ops/live' else await self.ready(request_id)
            if path=='/_ops/ready' and self.sink:
                self.sink.emit('dependency_check',ready=ready,request_id=request_id)
            response=JSONResponse({'status':'ok' if ready else 'unavailable'},status_code=200 if ready else 503,
                headers={'Cache-Control':'no-store','X-Robots-Tag':'noindex','X-Request-ID':request_id})
            return await response(scope,receive,send)
        if not self.sink: return await self.app(scope,receive,send)
        request_id = uuid.uuid4().hex  # Never accept a client identifier as log data.
        started = time.monotonic()
        base = {'request_id':request_id,'method':scope['method']}
        self.sink.emit('request_started',route=normalized_route(scope),**base)
        status = 500
        async def wrapped_send(message):
            nonlocal status
            if message['type']=='http.response.start':
                status=message['status']
                message=dict(message)
                message['headers']=list(message.get('headers',[]))+[(b'x-request-id',request_id.encode('ascii'))]
            await send(message)
        try:
            await self.app(scope,receive,wrapped_send)
        except BaseException as error:
            self.sink.emit('request_failed',route=normalized_route(scope),status=status,
                duration_ms=(time.monotonic()-started)*1000,error_type=error_kind(error),**base)
            raise
        else:
            self.sink.emit('request_finished',route=normalized_route(scope),status=status,
                duration_ms=(time.monotonic()-started)*1000,**base)


def install_diagnostics(app, service):
    if os.getenv('RM_DIAGNOSTICS_ENABLED','0')!='1': return
    from backend.database.session import DATABASE_PATH
    from backend.public.map_locations import cache_path, map_enabled
    # Explicit shared cache is required for admin incidents; public needs it only with map enabled.
    cache = cache_path() if (os.getenv('PUBLIC_GEOCODING_CACHE') or (service=='public' and map_enabled())) else None
    sink = configured_sink(service)
    app.state.operational_sink = sink
    app.add_middleware(OperationalMiddleware,sink=sink,database_path=DATABASE_PATH,cache_path=cache)

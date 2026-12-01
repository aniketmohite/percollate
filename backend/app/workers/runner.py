"""Lightweight local run execution: bounded slots, one child process per run, hard timeouts, per-run temp dirs.

No Celery/Redis. A ThreadPoolExecutor with N slots (PERCOLLATE_CALC_WORKERS, default 2) supervises runs; each run
executes in its own spawned process so a timeout can terminate it. Status transitions are short DB transactions.
On startup, runs left pending/running by a previous process are marked failed (RUN_INTERRUPTED).
"""
import logging, multiprocessing as mp, queue, shutil, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select, update

from app.contracts.models import ErrorCode
from app.core.config import get_settings
from app.db.models import Project, Run
from app.db.session import session_scope
from app.storage.paths import ensure_within, run_dir
from app.workers.procmem import tree_rss_kb

log = logging.getLogger('percollate.runs')
LONG_JOBS = {'bid_simulation', 'tender_analysis'}        # bounded by PERCOLLATE_LONG_RUN_TIMEOUT_SECONDS instead
ALLOWED = {'pending': {'running', 'failed', 'cancelled'},
           'running': {'succeeded', 'partial', 'blocked', 'failed', 'cancelled'}}
CANCELLABLE = {'bid_simulation', 'tender_analysis', 'market_analysis'}


def _orphan_guard(workdir: str) -> None:
    """If the API process dies (SIGKILL, power loss) this child is re-parented; it then stops the calculation engine it started
    and exits instead of computing for nobody. Temporary files are removed by the next server start (datadir.cleanup_orphans)."""
    import os, threading
    parent = os.getppid()

    def watch():
        while True:
            time.sleep(1.0)
            if os.getppid() != parent:
                _kill_engine_groups(Path(workdir)); os._exit(70)
    threading.Thread(target=watch, name='orphan-guard', daemon=True).start()


def _child(job_type: str, params: dict, ctx: dict, workdir: str, q) -> None:
    _orphan_guard(workdir)
    from app.workers.jobs import JOBS
    from app.workbook.ops import Blocked
    from app.calc.engine import EngineUnavailable
    try:
        q.put(('ok', JOBS[job_type](params, ctx, Path(workdir))))
    except Blocked as b:
        q.put(('ok', {'status': 'blocked', 'blocking_issues': b.issues}))
    except EngineUnavailable as e:
        q.put(('ok', {'status': 'failed_engine', 'error': {'code': 'ENGINE_UNAVAILABLE', 'message': str(e)[:200]}}))
    except Exception as e:  # structured, no traceback to the user
        q.put(('error', type(e).__name__, str(e)[:300]))


def build_ctx(user_id: str, project_id: str, snapshot: dict) -> dict:
    """Server-side paths for the job; derived from the snapshot's pinned source version, never from client input."""
    src = snapshot.get('source')
    if not src: return {}
    from app.workbook import kb
    from app.storage.paths import sources_dir
    d = sources_dir(user_id, project_id)
    out = {'source_id': src['source_id'], 'sha256': src['sha256'],
           'source_path': str(ensure_within(d, d / src['storage_ref'].split('/', 1)[1])),
           'analysis_dir': str(kb.analysis_dir(user_id, project_id, src['source_id']))}
    extra = []
    for x in snapshot.get('extra_sources') or []:             # e.g. tender amendments analysed with the main tender
        extra.append({'source_id': x['source_id'], 'sha256': x['sha256'], 'role': x.get('role'),
                      'source_path': str(ensure_within(d, d / x['storage_ref'].split('/', 1)[1]))})
    if extra: out['extra_sources'] = extra
    return out


def _kill_engine_groups(wd: Path) -> None:
    """Kill any LibreOffice process groups the job started (recorded by the engine) - covers run timeouts."""
    import os, signal
    f = wd / 'engine.pids'
    if not f.exists(): return
    for line in f.read_text().split():
        try: os.killpg(int(line), signal.SIGKILL)
        except (ProcessLookupError, PermissionError, ValueError): pass


def _storage_busy(e: Exception) -> bool:
    from sqlalchemy.exc import OperationalError
    return isinstance(e, OperationalError) or (isinstance(e, OSError) and getattr(e, 'errno', None) in (28, 5))


def retrying(fn, what: str, wait_s: float = 120.0):
    """Run a short DB transaction, retrying while the database is locked/busy or storage is temporarily failing (another
    writer, disk momentarily full). Gives up after `wait_s` and re-raises: callers then fall back to a safe state."""
    deadline, delay = time.monotonic() + wait_s, 0.2
    while True:
        try:
            return fn()
        except Exception as e:
            if not _storage_busy(e) or time.monotonic() > deadline: raise
            log.warning('storage busy during %s (%s); retrying', what, type(e).__name__)
            time.sleep(delay); delay = min(delay * 2, 5.0)


def transition(run_id: str, to: str, wait_s: float | None = None, **fields) -> bool:
    """Status change in one short transaction; retried while the database is busy so that no run is lost or left behind.
    If storage stays unavailable beyond the retry window the error propagates; the reconciler (RunManager) or the next start
    then marks the run interrupted, so it can never remain 'running' for ever."""
    w = get_settings().run_status_retry_seconds if wait_s is None else wait_s
    return retrying(lambda: _transition_once(run_id, to, dict(fields)), f'run {run_id[:12]} -> {to}', w)


def _transition_once(run_id: str, to: str, fields: dict) -> bool:
    with session_scope() as db:
        r = db.get(Run, run_id)
        if r is None or to not in ALLOWED.get(r.status, set()):
            log.warning('rejected transition run=%s %s->%s', run_id, getattr(r, 'status', None), to)
            return False
        r.status = to
        meta = dict(r.execution_metadata or {}); meta.update(fields.pop('meta', {}))
        r.execution_metadata = meta
        for k, v in fields.items(): setattr(r, k, v)
        return True


def _internal_message(run_id: str) -> str:
    return (f'The run failed because of an internal error (reference {run_id[:12]}). Nothing was changed; '
            'the details are in the server log.')


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


LIVE_SOURCES: list = []          # every run/agent manager in this process registers "runs I own" (one server per data dir)


class RunManager:
    def __init__(self, workers: int | None = None, timeout: float | None = None):
        s = get_settings()
        self.workers = workers or s.calc_workers
        self.timeout = timeout or s.run_timeout_seconds
        self.long_timeout = max(self.timeout, s.long_run_timeout_seconds)
        self.max_memory_mb = s.run_max_memory_mb
        self.pool = ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix='run-slot')
        self.ctx = mp.get_context('spawn')
        self._secrets: dict[str, dict] = {}
        self._procs: dict[str, object] = {}
        self._cancelled: set[str] = set()
        self._active: set[str] = set()                     # submitted to this manager and not finished
        self._live_src = lambda: set(self._active); LIVE_SOURCES.append(self._live_src)
        self._stop = threading.Event()
        self.reconcile_every = s.run_reconcile_seconds
        if self.reconcile_every > 0:
            threading.Thread(target=self._reconcile_loop, name='run-reconciler', daemon=True).start()

    GRACE_S = 30.0

    def _reconcile_loop(self):
        while not self._stop.wait(self.reconcile_every):
            try: self.reconcile()
            except Exception as e: log.warning('lost-run check skipped (%s)', type(e).__name__)

    def reconcile(self, grace_s: float | None = None) -> int:
        """Runs recorded as pending/running that no worker of this server owns (their final status could not be written, e.g.
        while storage was unavailable for longer than the retry window) are marked interrupted. One server per data directory
        (datadir lock), so 'not owned here' means 'owned by nobody'."""
        from datetime import timedelta
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=self.GRACE_S if grace_s is None else grace_s)
        live = set()
        for src in list(LIVE_SOURCES): live |= src()
        with session_scope() as db:
            rows = db.execute(select(Run).where(Run.status.in_(('pending', 'running')))).scalars().all()
            n = 0
            for r in rows:
                created = r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=timezone.utc)
                if r.id in live or created > cutoff: continue
                r.status = 'failed'
                r.error = {'code': ErrorCode.RUN_INTERRUPTED.value, 'message': 'The result of this run could not be recorded (for example while '
                           'storage was unavailable), so it is not reported. Re-run it.'}
                n += 1
            if n: log.warning('marked %d lost runs as interrupted', n)
            return n

    def cancel(self, run_id: str) -> bool:
        """Cancel a queued or running calculation run: a queued run is marked cancelled before it starts; a running one has its
        process (and any LibreOffice process group) killed, and its temporary files are removed by the normal cleanup."""
        self._cancelled.add(run_id)
        if transition(run_id, 'cancelled', wait_s=5, error={'code': 'RUN_CANCELLED', 'message': 'Cancelled by the user.'}, meta={'cancelled_at': _now()}):
            pr = self._procs.get(run_id)
            if pr is not None and pr.is_alive(): pr.kill()
            return True
        return False

    def submit(self, run_id: str, secrets: dict | None = None) -> None:
        # `secrets` (e.g. a decrypted provider config) travel in memory to the child process only; never persisted or logged.
        if secrets: self._secrets[run_id] = secrets
        self._active.add(run_id)
        self.pool.submit(self._execute, run_id)

    def _execute(self, run_id: str) -> None:
        """Never lets a run disappear or stay pending/running: any failure outside the job itself ends in a failed state."""
        try:
            self._execute_inner(run_id)
        except BaseException:
            log.error('run %s supervisor error: %s', run_id, traceback.format_exc(limit=4))
            try:
                transition(run_id, 'failed', meta={'finished_at': _now()},
                           error={'code': ErrorCode.INTERNAL.value, 'message': _internal_message(run_id)})
            except Exception:
                log.error('run %s could not be marked failed; the lost-run check will mark it interrupted', run_id)
        finally:
            self._active.discard(run_id)

    def _execute_inner(self, run_id: str) -> None:
        def load():
            with session_scope() as db:
                r = db.get(Run, run_id); p = db.get(Project, r.project_id)
                return r.type, dict(r.input_snapshot.get('params', {})), p.user_id, p.id, dict(r.input_snapshot)
        job_type, params, user_id, project_id, snapshot = retrying(load, f'run {run_id[:12]} start')
        ctx = build_ctx(user_id, project_id, snapshot)
        sec = self._secrets.pop(run_id, None)
        if sec: ctx['secrets'] = sec
        wd = run_dir(user_id, project_id, run_id) / 'tmp'
        ensure_within(get_settings().data_dir, wd)
        if not transition(run_id, 'running', meta={'started_at': _now(), 'worker_slots': self.workers}):
            return
        t0 = time.perf_counter(); proc = None
        try:
            wd.mkdir(parents=True, exist_ok=False)
            q = self.ctx.Queue()
            proc = self.ctx.Process(target=_child, args=(job_type, params, ctx, str(wd), q), daemon=True)
            proc.start(); self._procs[run_id] = proc
            if run_id in self._cancelled: proc.kill()
            limit = self.long_timeout if job_type in LONG_JOBS else self.timeout
            # Drain the result queue WHILE waiting: a child cannot exit until a large result has been read from the pipe, so
            # join-then-get deadlocks for results bigger than the pipe buffer (found in Phase 5 with multi-capacity simulations).
            got, end = None, time.monotonic() + limit
            mem_limit_kb = self.max_memory_mb * 1024; peak_kb = 0; next_sample = 0.0; over = False
            while time.monotonic() < end and run_id not in self._cancelled:
                if time.monotonic() >= next_sample:
                    kb = tree_rss_kb(proc.pid) or 0; peak_kb = max(peak_kb, kb); next_sample = time.monotonic() + 0.5
                    if mem_limit_kb and kb > mem_limit_kb:
                        over = True; break
                try:
                    got = q.get(timeout=0.25); break
                except queue.Empty:
                    if not proc.is_alive():
                        try: got = q.get(timeout=1)
                        except queue.Empty: pass
                        break
            proc.join(5 if got is not None else 0.1)
            meta = {'finished_at': _now(), 'duration_ms': int((time.perf_counter() - t0) * 1000), 'pid': proc.pid,
                    'peak_rss_mb': round(peak_kb / 1024)}
            if over:
                _kill_engine_groups(wd); proc.kill(); proc.join(5)
                self._cleanup(wd)
                log.warning('run %s stopped: process tree used %d MB (limit %d MB)', run_id, peak_kb // 1024, self.max_memory_mb)
                transition(run_id, 'failed', meta=meta, error={'code': ErrorCode.LIMIT_EXCEEDED.value,
                           'message': f'The run used more than {self.max_memory_mb} MB of memory and was stopped. The input is too large '
                                      'or unusually built (for example a compressed stream that expands to gigabytes). Nothing was changed.'})
                return
            if run_id in self._cancelled:
                if proc.is_alive(): proc.kill(); proc.join(5)
                return                                                  # already transitioned to cancelled
            if got is None and proc.is_alive():
                proc.kill(); proc.join(5)
                self._cleanup(wd)                                  # clean up BEFORE reporting: a client seeing "failed" sees no leftovers
                transition(run_id, 'failed', meta=meta, error={'code': ErrorCode.RUN_TIMEOUT.value,
                           'message': f'The run exceeded the {limit:g}s limit and was stopped.'})
                return
            try:
                out = got if got is not None else q.get(timeout=2)
            except queue.Empty:
                transition(run_id, 'failed', meta=meta, error={'code': ErrorCode.INTERNAL.value,
                           'message': f'The run stopped unexpectedly (exit code {proc.exitcode}).'})
                return
            if out[0] == 'error':
                log.error('run %s (%s) failed: %s: %s', run_id, job_type, out[1], out[2])       # diagnostics stay in the server log
                transition(run_id, 'failed', meta=meta, error={'code': ErrorCode.INTERNAL.value, 'message': _internal_message(run_id)})
                return
            res = out[1]; status = res.get('status')
            if status == 'blocked':
                if not res.get('blocking_issues'):
                    transition(run_id, 'failed', meta=meta, error={'code': ErrorCode.INTERNAL.value, 'message': 'Blocked result without blockers.'})
                    return
                transition(run_id, 'blocked', meta=meta, results={'blocking_issues': res['blocking_issues']})
            elif status in ('succeeded', 'partial'):
                # Persist derived state (knowledge base) BEFORE announcing completion: a client that sees "succeeded" must be able
                # to read the results, and must not race a late write that could overwrite decisions made in between.
                saved = self._post_hook(run_id, job_type, snapshot, res.get('results', {}))
                if saved is not True:
                    transition(run_id, 'failed', meta=meta, error={'code': saved, 'message':
                               'The calculation finished but its results could not be saved, so it is not reported as successful. '
                               f'Re-run it (reference {run_id[:12]}).'})
                    return
                transition(run_id, status, meta=meta, results=res.get('results', {}))
            elif status == 'failed_engine':
                transition(run_id, 'failed', meta=meta, error=res.get('error') or {'code': ErrorCode.ENGINE_FAILURE.value, 'message': 'Calculation failed.'})
            else:
                transition(run_id, 'failed', meta=meta, error={'code': ErrorCode.INTERNAL.value, 'message': 'Invalid job result.'})
        except Exception:
            log.error('run %s crashed: %s', run_id, traceback.format_exc(limit=3))
            transition(run_id, 'failed', meta={'finished_at': _now()}, error={'code': ErrorCode.INTERNAL.value, 'message': _internal_message(run_id)})
        finally:
            self._procs.pop(run_id, None); self._cancelled.discard(run_id)
            if proc is not None and proc.is_alive(): proc.kill(); proc.join(5)
            self._cleanup(wd)

    @staticmethod
    def _cleanup(wd):
        _kill_engine_groups(wd)
        for _ in range(10):                                        # LibreOffice may still hold files for a moment after a kill
            shutil.rmtree(wd, ignore_errors=True)
            if not wd.exists(): break
            time.sleep(0.3)
        try: wd.parent.rmdir()                                     # remove empty run dir; keep it if a job left artefacts
        except OSError: pass

    def _post_hook(self, run_id, job_type, snapshot, results):
        """Persist derived state. Returns True, or the error code to report (the run is then NOT reported as successful)."""
        from app.workbook.kb import HOOKS
        if job_type not in HOOKS: return True
        def once():
            with session_scope() as db: run = db.get(Run, run_id)
            HOOKS[job_type](run, snapshot, results)
        try:
            retrying(once, f'run {run_id[:12]} save results')
            return True
        except Exception as e:
            log.error('post-run hook failed run=%s: %s', run_id, traceback.format_exc(limit=3))
            return ErrorCode.STORAGE_UNAVAILABLE.value if _storage_busy(e) else ErrorCode.INTERNAL.value

    def shutdown(self, wait: bool = True) -> None:
        self._stop.set()
        if self._live_src in LIVE_SOURCES: LIVE_SOURCES.remove(self._live_src)
        self.pool.shutdown(wait=wait, cancel_futures=True)


def recover_interrupted() -> int:
    """Mark runs orphaned by a previous process as failed. Called at startup before new work is accepted."""
    with session_scope() as db:
        res = db.execute(update(Run).where(Run.status.in_(('pending', 'running'))).values(
            status='failed', error={'code': ErrorCode.RUN_INTERRUPTED.value, 'message': 'The application restarted while this run was in progress. Re-run it.'}))
        return res.rowcount or 0

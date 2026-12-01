"""Phase 6B real-process harness: runs the application as a separate uvicorn process (exactly as a reviewer starts it) against
an isolated data directory, so tests can kill, restart, overload and measure it. Hermetic by default: provider 'none' and the
developer's .env is ignored. Nothing here knows about any particular input file."""
import contextlib, json, os, signal, socket, subprocess, sys, tempfile, time
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND.parent
# Before/after measurements: run the SERVER from another checkout (e.g. the pre-test snapshot) with its own interpreter.
SERVER_BACKEND = Path(os.environ.get('P6B_SERVER_BACKEND') or BACKEND)
SERVER_PYTHON = os.environ.get('P6B_SERVER_PYTHON') or sys.executable
CSRF = {'X-Percollate-CSRF': '1'}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0)); return s.getsockname()[1]


def base_env(data_dir: Path, **extra) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith('PERCOLLATE_') and not k.endswith('_API_KEY')}
    env.update({'PERCOLLATE_DATA_DIR': str(data_dir), 'PERCOLLATE_SECRET_KEY': 'phase6b-harness-secret',
                'PERCOLLATE_IGNORE_DOTENV': '1', 'PERCOLLATE_LLM_PROVIDER': 'none', 'PERCOLLATE_ENGINE_SELFCHECK_ON_STARTUP': 'true',
                'PYTHONUNBUFFERED': '1'})
    env.update({k: str(v) for k, v in extra.items()})
    return env


def migrate(env: dict) -> None:
    subprocess.run([SERVER_PYTHON, '-m', 'alembic', 'upgrade', 'head'], cwd=SERVER_BACKEND, env=env, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Server:
    def __init__(self, data_dir: Path | None = None, port: int | None = None, engine: bool = True, migrate_db: bool = True, **extra):
        self.root = Path(data_dir).parent if data_dir else Path(tempfile.mkdtemp(prefix='p6b-'))
        self.data_dir = Path(data_dir) if data_dir else self.root / 'data'
        self.port = port or free_port()
        self.env = base_env(self.data_dir, PERCOLLATE_ENGINE_SELFCHECK_ON_STARTUP='true' if engine else 'false', **extra)
        self.engine = engine
        self.proc: subprocess.Popen | None = None
        self.log_path = self.root / f'server-{self.port}.log'
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if migrate_db: migrate(self.env)

    @property
    def url(self) -> str:
        return f'http://127.0.0.1:{self.port}'

    def start(self, wait: bool = True, timeout: float = 120) -> 'Server':
        self._log = open(self.log_path, 'ab')
        self.proc = subprocess.Popen([SERVER_PYTHON, '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', str(self.port)],
                                     cwd=SERVER_BACKEND, env=self.env, stdout=self._log, stderr=subprocess.STDOUT)
        if wait: self.wait_ready(timeout)
        return self

    def wait_ready(self, timeout: float = 120) -> dict:
        t0 = time.time(); last = None
        while time.time() - t0 < timeout:
            if self.proc and self.proc.poll() is not None:
                raise RuntimeError(f'server exited rc={self.proc.returncode}: {self.log_tail()}')
            try:
                last = httpx.get(self.url + '/api/readiness', timeout=5).json()
                eng = last['calculation_engine']
                if not self.engine or eng.get('available') or eng.get('status') in ('failed', 'missing', 'disabled'):
                    return last
            except (httpx.HTTPError, ValueError, KeyError):
                pass
            time.sleep(0.3)
        raise TimeoutError(f'server not ready: {last}')

    def log_tail(self, n: int = 4000) -> str:
        try: return self.log_path.read_text(errors='replace')[-n:]
        except OSError: return ''

    def stop(self, sig=signal.SIGTERM, timeout: float = 60) -> int | None:
        if not self.proc or self.proc.poll() is not None: return self.proc.returncode if self.proc else None
        self.proc.send_signal(sig)
        try: return self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill(); return self.proc.wait(10)

    def crash(self) -> None:
        """SIGKILL the server process only (simulates a crash / power loss of the API process; children are NOT signalled)."""
        if self.proc and self.proc.poll() is None:
            self.proc.kill(); self.proc.wait(10)

    def client(self, timeout: float = 120, keepalive: bool = True) -> httpx.Client:
        lim = httpx.Limits() if keepalive else httpx.Limits(max_keepalive_connections=0)
        return httpx.Client(base_url=self.url, headers=CSRF, timeout=timeout, limits=lim)

    def rss_kb(self) -> int:
        return proc_rss_kb(self.proc.pid) if self.proc else 0

    def __enter__(self): return self.start()

    def __exit__(self, *a):
        self.stop()
        for p in processes_mentioning(str(self.data_dir)): _kill(p['pid'])


# ----------------------------------------------------------------- process inspection (ps; no extra dependencies)
def ps_table() -> list[dict]:
    out = subprocess.run(['ps', '-A', '-ww', '-o', 'pid=,ppid=,pgid=,rss=,command='], capture_output=True, text=True).stdout
    rows = []
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 5: continue
        try: rows.append({'pid': int(parts[0]), 'ppid': int(parts[1]), 'pgid': int(parts[2]), 'rss_kb': int(parts[3]), 'cmd': parts[4]})
        except ValueError: pass
    return rows


def processes_mentioning(text: str) -> list[dict]:
    me = os.getpid()
    return [r for r in ps_table() if text in r['cmd'] and r['pid'] != me and 'ps -A' not in r['cmd']]


def soffice_processes(text: str | None = None) -> list[dict]:
    return [r for r in ps_table() if ('soffice' in r['cmd'] or 'oosplash' in r['cmd']) and (text is None or text in r['cmd'])]


def descendants(pid: int) -> list[dict]:
    rows = ps_table(); kids, frontier = [], {pid}
    while frontier:
        nxt = {r['pid'] for r in rows if r['ppid'] in frontier}
        kids += [r for r in rows if r['pid'] in nxt]; frontier = nxt
    return kids


def proc_rss_kb(pid: int) -> int:
    r = subprocess.run(['ps', '-o', 'rss=', '-p', str(pid)], capture_output=True, text=True).stdout.strip()
    return int(r) if r.isdigit() else 0


def tree_rss_kb(pid: int) -> int:
    return proc_rss_kb(pid) + sum(d['rss_kb'] for d in descendants(pid))


def open_fds(pid: int) -> int:
    r = subprocess.run(['lsof', '-p', str(pid)], capture_output=True, text=True).stdout
    return max(0, len(r.splitlines()) - 1)


def _kill(pid: int) -> None:
    try: os.kill(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError): pass


# ----------------------------------------------------------------- API helpers over HTTP
def register(c: httpx.Client, email: str, password: str = 'phase6b-password') -> dict:
    r = c.post('/api/auth/register', json={'email': email, 'password': password})
    if r.status_code == 409: r = c.post('/api/auth/login', json={'email': email, 'password': password})
    assert r.status_code in (200, 201), r.text
    return r.json()


def project(c: httpx.Client, name: str) -> str:
    r = c.post('/api/projects', json={'name': name}); assert r.status_code == 201, r.text
    return r.json()['id']


def upload(c: httpx.Client, pid: str, name: str, data: bytes, category: str) -> httpx.Response:
    return c.post(f'/api/projects/{pid}/sources', data={'category': category}, files={'file': (name, data, 'application/octet-stream')})


def wait_run(c: httpx.Client, pid: str, rid: str, timeout: float = 600) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = c.get(f'/api/projects/{pid}/runs/{rid}')
        if r.status_code == 200 and r.json()['status'] not in ('pending', 'running'): return r.json()
        time.sleep(0.3)
    return {'status': 'harness_timeout', 'id': rid}


def err(resp: httpx.Response):
    try: e = resp.json().get('error') or resp.json()
    except Exception: return resp.text[:300]
    return {k: e.get(k) for k in ('code', 'message') if isinstance(e, dict) and k in e} or e


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, default=str))


def confirm_model(c: httpx.Client, pid: str, sid: str, meta: dict) -> None:
    """Confirm the tariff input and equity-IRR output, exactly as a user does in the workbench before running scenarios."""
    base = f'/api/projects/{pid}/workbooks/{sid}'
    for kind, key, concept in (('input', 'tariff', 'tariff'), ('output', 'equity_irr', 'equity_irr')):
        r = c.post(f'{base}/mappings', json={'kind': kind, 'cell': meta['cells'][key], 'concept': concept})
        assert r.status_code == 200, r.text

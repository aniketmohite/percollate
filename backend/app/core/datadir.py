"""Data-directory ownership: one server process per data directory, private permissions, and cleanup after a crash.

* Exclusive lock (`server.lock`, POSIX flock). A second server started on the same directory refuses to start instead of
  marking the first server's live runs as interrupted (Phase 6B: a second instance turned a running, later successful run into
  a failed one). Re-entrant inside one process (the test client starts the same app more than once).
* Private permissions: the directory is 0700 and new files are created owner-only (umask 077), so other local OS accounts can
  read neither the uploaded documents, nor the database (password hashes, project knowledge), nor the signing secret.
* Crash cleanup: a run's temporary directory and any calculation-engine process groups it recorded are removed/killed at the
  next start (after SIGKILL or power loss the previous process could not do it).
"""
import logging, os, shutil, signal, threading
from pathlib import Path

log = logging.getLogger('percollate.datadir')
_held: dict[str, list] = {}                     # resolved dir -> [fd, refcount]
_guard = threading.Lock()


class DataDirInUse(RuntimeError):
    pass


def acquire(data_dir: Path) -> bool:
    """Returns True when this call took the lock (first holder in this process), False when it was already held here."""
    import fcntl
    key = str(Path(data_dir).resolve())
    with _guard:
        if key in _held:
            _held[key][1] += 1; return False
        Path(data_dir).mkdir(parents=True, exist_ok=True)
        fd = os.open(Path(data_dir) / 'server.lock', os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            try: other = os.pread(fd, 32, 0).decode(errors='ignore').strip()
            except OSError: other = '?'
            os.close(fd)
            raise DataDirInUse(f'Another Percollate server (pid {other or "?"}) is already using the data directory {data_dir}. '
                               'Stop it first, or set PERCOLLATE_DATA_DIR to a different directory.')
        os.ftruncate(fd, 0); os.pwrite(fd, str(os.getpid()).encode(), 0)
        _held[key] = [fd, 1]
        return True


def release(data_dir: Path) -> None:
    import fcntl
    key = str(Path(data_dir).resolve())
    with _guard:
        h = _held.get(key)
        if not h: return
        h[1] -= 1
        if h[1] > 0: return
        try: fcntl.flock(h[0], fcntl.LOCK_UN)
        finally:
            os.close(h[0]); _held.pop(key, None)


def make_private(data_dir: Path) -> int:
    """Owner-only access for the data directory and everything the application created in it, including files written by an
    earlier version: directories 0700, files 0600, stored originals 0400 (kept read-only). New files: umask 077.
    Returns the number of entries whose permissions were tightened."""
    os.umask(0o077)
    n = 0
    root = Path(data_dir)
    for dirpath, dirnames, filenames in os.walk(root):
        d = Path(dirpath)
        n += _tighten(d, 0o700)
        for f in filenames:
            p = d / f
            if p.is_symlink(): continue
            original = d.name == 'sources' and not f.startswith('.')
            n += _tighten(p, 0o400 if original else 0o600)
    return n


def _tighten(p: Path, mode: int) -> int:
    """Directories -> 0700, stored originals -> 0400; any other file keeps its owner bits and loses group/other access."""
    try:
        cur = p.stat().st_mode & 0o777
        want = mode if mode in (0o700, 0o400) else cur & 0o700
        if cur != want:
            os.chmod(p, want); return 1
    except OSError as e:
        log.warning('could not restrict permissions of %s: %s', p.name, e)
    return 0


def _commands() -> dict[int, str]:
    import subprocess
    try:
        out = subprocess.run(['ps', '-A', '-ww', '-o', 'pid=,command='], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    rows = {}
    for line in out.splitlines():
        p = line.strip().split(None, 1)
        if len(p) == 2 and p[0].isdigit(): rows[int(p[0])] = p[1]
    return rows


def cleanup_orphans(data_dir: Path) -> int:
    """Kill calculation-engine process groups left by runs of a previous process and remove their temporary directories.
    A recorded pid is killed only if that process's command line still contains the run's own temporary path, so a pid
    reused after a reboot is never touched. Called while holding the data-directory lock (no live run of this server)."""
    users = Path(data_dir) / 'users'
    if not users.exists(): return 0
    tmps = list(users.glob('*/projects/*/runs/*/tmp'))
    if not tmps: return 0
    cmds = _commands(); n = 0
    for tmp in tmps:
        f = tmp / 'engine.pids'
        if f.exists():
            for line in f.read_text().split():
                try: pid = int(line)
                except ValueError: continue
                if str(tmp) in cmds.get(pid, ''):
                    try: os.killpg(pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError, OSError): pass
        shutil.rmtree(tmp, ignore_errors=True)
        try: tmp.parent.rmdir()
        except OSError: pass
        n += 1
    return n


def restrict_env_files(paths) -> list[str]:
    """The .env files hold the provider API key: owner-only. Returns the names of files that had to be tightened."""
    fixed = []
    for p in paths:
        p = Path(p)
        try:
            if p.is_file() and not p.is_symlink() and p.stat().st_mode & 0o077:
                os.chmod(p, p.stat().st_mode & 0o700); fixed.append(str(p.name))
        except OSError as e:
            log.warning('could not restrict permissions of %s: %s', p.name, e)
    return fixed

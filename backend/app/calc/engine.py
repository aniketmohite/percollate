"""Production LibreOffice calculation adapter (promoted from the Phase 1 spike after review; not imported from spikes).

Batch recalculation of independent scenario COPIES in one soffice process per chunk:
per-run temp dir and profile (copied from the hardened template: recalc-on-load forced, macros disabled, links never
updated), explicit argv (no shell), hard timeout with process-group kill, output integrity checks. Reported error codes
are LibreOffice's, not claimed to equal Excel's. Hardening + process isolation is NOT a full OS sandbox.
"""
import os, shutil, signal, subprocess, time
from pathlib import Path

from app.calc.libreoffice import engine_state, find_soffice, profile_template
from app.core.config import get_settings
from app.workbook import patching
from app.workbook.xmlread import read_values, sheet_parts
import zipfile

MAX_BATCH = 25


class EngineUnavailable(RuntimeError):
    pass


_NOISE = ('fontconfig', 'warning:', 'javaldx', 'gtk-', 'dbus')


def engine_message(stderr: str, rc) -> str:
    """User-facing engine failure: the meaningful line from LibreOffice, without library warnings (raw text goes to the log)."""
    lines = [l.strip() for l in (stderr or '').splitlines() if l.strip() and not l.strip().lower().startswith(_NOISE)]
    if lines:
        msg = lines[-1].removeprefix('Error:').strip().rstrip('.')
        return f'LibreOffice could not process the file: {msg}.'[:200]
    return f'LibreOffice stopped without producing a result (exit code {rc}).'


log = __import__('logging').getLogger('percollate.engine')


def _convert(soffice: str, profile: Path, files: list[Path], outdir: Path, timeout: float) -> tuple[int | None, str]:
    """One soffice process for a chunk. Its process-group id is recorded in the run dir so the supervising runner can kill
    it if the whole run times out (the run's child process alone does not own soffice's separate session)."""
    cmd = [soffice, f'-env:UserInstallation={profile.as_uri()}', '--headless', '--norestore', '--nologo', '--nodefault',
           '--nolockcheck', '--convert-to', 'xlsx:Calc MS Excel 2007 XML', '--outdir', str(outdir)] + [str(f) for f in files]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    pidfile = outdir.parent / 'engine.pids'
    with open(pidfile, 'a') as fh: fh.write(f'{p.pid}\n')
    try:
        _, err = p.communicate(timeout=timeout)
        return p.returncode, err.decode(errors='ignore')[:300]
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL); p.communicate()
        return None, f'timeout after {timeout:.0f}s (process group killed)'


def recalc(source: Path, scenarios: list[dict], outputs: list[str] | None, workdir: Path, deadline: float | None = None) -> list[dict]:
    """scenarios: [{'id', 'values': {cell: v}, 'formulas': {cell: f}}]. outputs=None -> every formula cell.
    Returns one result per scenario: {'id','status': ok|failed,'values','error','ms'}. Scenario failures are independent."""
    soffice = find_soffice()
    if not soffice: raise EngineUnavailable('LibreOffice not found')
    tpl = profile_template(soffice)
    prof = workdir / 'lo-profile'
    if not prof.exists(): shutil.copytree(tpl, prof)
    src = source.read_bytes()
    with zipfile.ZipFile(source) as z: expected_sheets = set(sheet_parts(z))
    results, jobs = {}, []
    for i, sc in enumerate(scenarios):
        sid = str(sc.get('id', i))
        try:
            data = patching.apply(src, sc.get('values'), sc.get('formulas')) if (sc.get('values') or sc.get('formulas')) else src
        except patching.PatchError as e:
            results[sid] = {'id': sid, 'status': 'failed', 'error': {'code': 'INPUT_NOT_EDITABLE', 'message': str(e)}}; continue
        f = workdir / f's{i:03d}.xlsx'; f.write_bytes(data); jobs.append((sid, f))
    s = get_settings()
    for c0 in range(0, len(jobs), MAX_BATCH):
        chunk = jobs[c0:c0 + MAX_BATCH]
        out = workdir / f'out{c0:03d}'; out.mkdir(exist_ok=True)
        budget = min(s.engine_timeout_seconds + 2.0 * len(chunk), (deadline - time.time()) if deadline else 1e9)
        if budget <= 1:
            for sid, _ in chunk: results[sid] = {'id': sid, 'status': 'failed', 'error': {'code': 'ENGINE_TIMEOUT', 'message': 'time budget exhausted'}}
            continue
        t0 = time.perf_counter()
        rc, err = _convert(soffice, prof, [f for _, f in chunk], out, budget)
        ms = int((time.perf_counter() - t0) * 1000 / max(1, len(chunk)))
        for sid, f in chunk:
            o = out / f.name
            if rc is None or not o.exists():
                if rc is not None: log.warning('engine failure rc=%s: %s', rc, (err or '')[-300:])
                msg = (f'The calculation did not finish within {budget:.0f} s; the engine was stopped.' if rc is None else engine_message(err, rc))
                results[sid] = {'id': sid, 'status': 'failed', 'error': {'code': 'ENGINE_TIMEOUT' if rc is None else 'ENGINE_FAILURE', 'message': msg}}
                continue
            try:
                with zipfile.ZipFile(o) as z:
                    got_sheets = set(sheet_parts(z))
                if got_sheets != expected_sheets:
                    raise ValueError(f'sheet set changed after recalculation: {sorted(expected_sheets ^ got_sheets)[:5]}')
                vals = read_values(o, set(outputs) if outputs is not None else None, formulas_only=outputs is None)
                missing = [k for k in (outputs or []) if k not in vals]
                results[sid] = {'id': sid, 'status': 'ok', 'values': vals, 'missing_outputs': missing, 'ms_per_scenario': ms}
            except Exception as e:
                results[sid] = {'id': sid, 'status': 'failed', 'error': {'code': 'ENGINE_FAILURE', 'message': f'output unreadable: {type(e).__name__}: {e}'[:200]}}
            finally:
                o.unlink(missing_ok=True); f.unlink(missing_ok=True)
    return [results[str(sc.get('id', i))] for i, sc in enumerate(scenarios)]


def require_available():
    st = engine_state()
    if not st.get('available'):
        raise EngineUnavailable(st.get('detail') or 'calculation engine unavailable (self-check not passed)')

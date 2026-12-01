"""LibreOffice engine availability: discovery + startup self-check (canary). Phase 2 scope only.

Canary: a generated workbook whose cached value is deliberately WRONG (A2 '=A1*3' cached as 999). If the converted
output still says 999, LibreOffice is trusting caches (mis-configured) and calculation is reported unavailable.
Per-run profile + temp dir + process-group kill + no shell, as proven in Phase 1. Recalculation jobs come in Phase 3.
"""
import io, os, re, shutil, signal, subprocess, tempfile, threading, time, zipfile
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import get_settings

HARDENED = Path(__file__).with_name('lo_registrymodifications.xcu')
_state = {'status': 'not_checked', 'available': False}
_lock = threading.Lock()


def find_soffice() -> str | None:
    s = get_settings()
    for c in [s.soffice_path, shutil.which('soffice'), '/Applications/LibreOffice.app/Contents/MacOS/soffice',
              '/usr/bin/soffice', '/usr/lib/libreoffice/program/soffice']:
        if c and Path(c).is_file() and os.access(c, os.X_OK):
            return c
    return None


def _run(cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL); p.communicate()
        raise
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def profile_template(soffice: str) -> Path:
    """Initialise the hardened profile once (first start rewrites settings, so re-apply ours afterwards)."""
    tpl = get_settings().data_dir / 'engine' / 'lo-profile-template'
    if (tpl / '.initialised').exists():
        return tpl
    shutil.rmtree(tpl, ignore_errors=True); (tpl / 'user').mkdir(parents=True)
    shutil.copyfile(HARDENED, tpl / 'user' / 'registrymodifications.xcu')
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / 'x.csv').write_text('1\n')
        _run([soffice, f'-env:UserInstallation={tpl.as_uri()}', '--headless', '--norestore', '--nologo', '--nodefault',
              '--nolockcheck', '--convert-to', 'xlsx', '--outdir', td, str(Path(td) / 'x.csv')], 120)
    reg = tpl / 'user' / 'registrymodifications.xcu'
    items = re.findall(r'<item .*?</item>', HARDENED.read_text(), re.S)
    reg.write_text(reg.read_text().replace('</oor:items>', '\n'.join(items) + '\n</oor:items>'))
    (tpl / '.initialised').write_text('ok')
    return tpl


def canary_bytes() -> bytes:
    parts = {
        '[Content_Types].xml': '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
        '_rels/.rels': '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        'xl/workbook.xml': '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Canary" sheetId="1" r:id="rId1"/></sheets></workbook>',
        'xl/_rels/workbook.xml.rels': '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        'xl/worksheets/sheet1.xml': '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1"><v>2</v></c></row><row r="2"><c r="A2"><f>A1*3</f><v>999</v></c></row></sheetData></worksheet>',
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, x in parts.items(): z.writestr(n, x)
    return buf.getvalue()


def self_check() -> dict:
    s = get_settings(); t0 = time.perf_counter()
    res = {'checked_at': datetime.now(timezone.utc).isoformat()}
    soffice = find_soffice()
    if not soffice:
        return {**res, 'status': 'missing', 'available': False,
                'detail': 'LibreOffice not found. Install it (macOS: brew install --cask libreoffice; Debian/Ubuntu: apt-get install libreoffice-calc) or set PERCOLLATE_SOFFICE_PATH.'}
    try:
        ver = _run([soffice, '--version'], 30).stdout.decode(errors='ignore').strip().split('\n')[0][:80]
        tpl = profile_template(soffice)
        with tempfile.TemporaryDirectory(prefix='lo-canary-') as td:
            td = Path(td); prof = td / 'profile'; shutil.copytree(tpl, prof); (td / 'o').mkdir()
            (td / 'canary.xlsx').write_bytes(canary_bytes())
            p = _run([soffice, f'-env:UserInstallation={prof.as_uri()}', '--headless', '--norestore', '--nologo', '--nodefault',
                      '--nolockcheck', '--convert-to', 'xlsx', '--outdir', str(td / 'o'), str(td / 'canary.xlsx')], s.engine_timeout_seconds)
            out = td / 'o' / 'canary.xlsx'
            if p.returncode != 0 or not out.exists():
                return {**res, 'status': 'failed', 'available': False, 'version': ver, 'detail': f'conversion failed (rc={p.returncode})'}
            with zipfile.ZipFile(out) as z:
                sheet = next(n for n in z.namelist() if n.startswith('xl/worksheets/sheet'))
                m = re.search(r'<c r="A2"[^>]*>.*?<v>([^<]*)</v>', z.read(sheet).decode(), re.S)
            got = float(m.group(1)) if m else None
        ok = got == 6.0
        return {**res, 'status': 'ok' if ok else 'failed', 'available': ok, 'version': ver, 'canary_value': got,
                'duration_ms': int((time.perf_counter() - t0) * 1000),
                'detail': 'recalculation verified' if ok else 'LibreOffice returned the stale cached value: recalculation-on-load is not active'}
    except subprocess.TimeoutExpired:
        return {**res, 'status': 'failed', 'available': False, 'detail': 'self-check timed out'}
    except Exception as e:
        return {**res, 'status': 'failed', 'available': False, 'detail': f'self-check error: {type(e).__name__}'}


def run_self_check_async() -> None:
    def work():
        with _lock: _state.update(status='checking', available=False)
        r = self_check()
        with _lock: _state.clear(); _state.update(r)
    threading.Thread(target=work, name='engine-selfcheck', daemon=True).start()


def engine_state() -> dict:
    with _lock: return dict(_state)


def set_state(**kw) -> None:
    with _lock: _state.clear(); _state.update(kw)

"""Experimental common evaluation interface + three candidate adapters (Phase 1 only; NOT production code).

Interface (every adapter):
    eng = Adapter(); h = eng.load(src_path, workdir)        # copies the source into workdir; never touches the source
    eng.capabilities(h) -> dict                             # functions used / unsupported features found up front
    res = eng.recalc(h, overrides, outputs)                 # overrides: {"Sheet!A1": value} on CONSTANT cells only
    res.values -> {"Sheet!A1": float|str|bool|None|Err}     # Err = str starting with '#', or 'MISSING'
    res.flags  -> {"Sheet!A1": "unsupported:..."|"circular"|"error:..."}
    res.ms
    eng.close(h)                                            # removes workdir resources
"""
import os, re, shutil, signal, subprocess, sys, tempfile, time, json, uuid
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path.insert(0, str(P1 / 'fixtures'))
sys.path.insert(0, str(P1.parent / 'phase-0'))
import xml_patch as xp


class LoadError(Exception):
    pass


@dataclass
class Result:
    values: dict = field(default_factory=dict)
    flags: dict = field(default_factory=dict)
    ms: float = 0.0
    engine_errors: list = field(default_factory=list)


def split(key):
    s, c = key.rsplit('!', 1)
    if s.startswith("'") and s.endswith("'"): s = s[1:-1].replace("''", "'")
    return s, c


def norm_err(v):
    """Normalise engine-specific error representations to '#XXX' strings."""
    if v is None: return None
    s = str(v)
    return s if s.startswith('#') else None


# --------------------------------------------------------------------------- A: Phase 0 prototype
class Prototype:
    name = 'A_prototype'

    def load(self, src, workdir):
        import xlsx_inspect
        from mini_eval import Workbook
        dst = Path(workdir) / Path(src).name; shutil.copyfile(src, dst)
        t = time.perf_counter()
        try:
            j = Path(workdir) / 'parsed.json'; xlsx_inspect.main(str(dst), str(j)); wb = Workbook(str(j))
        except Exception as e:
            raise LoadError(f'{type(e).__name__}: {e}')
        return dict(wb=wb, path=dst, load_ms=(time.perf_counter() - t) * 1000)

    def capabilities(self, h):
        from mini_eval import Workbook
        fns = set()
        for c in h['wb'].cells.values():
            if c['formula']:
                fns |= {f.upper() for f in re.findall(r'([A-Za-z_][\w.]*)\(', c['formula'])}
        return dict(functions=sorted(fns), unsupported=sorted(f for f in fns if f not in Workbook.FUNCS))

    def recalc(self, h, overrides, outputs):
        from mini_eval import XLError, Unsupported
        wb = h['wb']; wb.overrides.clear(); wb.cache.clear()
        for k, v in overrides.items(): wb.set(*split(k), v)
        r = Result(); t = time.perf_counter()
        for k in outputs:
            s, c = split(k)
            try:
                v = wb.value(s, c)
                if isinstance(v, XLError): r.values[k] = v.code; r.flags[k] = 'error:' + v.code
                else: r.values[k] = v
            except Unsupported as e:
                r.values[k] = 'UNSUPPORTED'; r.flags[k] = f'unsupported:{e}'
            except XLError as e:
                code = 'CIRCULAR' if e.code.startswith('CIRCULAR') else e.code
                r.values[k] = code; r.flags[k] = 'circular' if code == 'CIRCULAR' else 'error:' + code
            except RecursionError:
                r.values[k] = 'UNSUPPORTED'; r.flags[k] = 'unsupported:recursion-depth'
        r.ms = (time.perf_counter() - t) * 1000
        return r

    def close(self, h): pass


# --------------------------------------------------------------------------- B: formulas library
class FormulasLib:
    name = 'B_formulas'

    def __init__(self, circular=False):
        self.circular = circular

    def load(self, src, workdir):
        import warnings, formulas
        warnings.filterwarnings('ignore')
        dst = Path(workdir) / Path(src).name; shutil.copyfile(src, dst)
        t = time.perf_counter()
        try:
            xl = formulas.ExcelModel().loads(str(dst)).finish(circular=self.circular)
        except Exception as e:
            raise LoadError(f'{type(e).__name__}: {str(e)[:200]}')
        return dict(xl=xl, base=dst.name, load_ms=(time.perf_counter() - t) * 1000)

    def key(self, h, k):
        s, c = split(k)
        return f"'[{h['base']}]{s.upper()}'!{c}"

    def capabilities(self, h):
        return dict(functions='n/a (parsed into a dispatch graph)', unsupported='reported as #NAME? at evaluation time')

    def recalc(self, h, overrides, outputs):
        import numpy as np
        r = Result(); t = time.perf_counter()
        ins = {self.key(h, k): v for k, v in overrides.items()}
        try:
            sol = h['xl'].calculate(inputs=ins, outputs=[self.key(h, k) for k in outputs])
        except Exception as e:
            r.engine_errors.append(f'{type(e).__name__}: {str(e)[:200]}')
            for k in outputs: r.values[k] = 'ENGINE_ERROR'; r.flags[k] = 'error:engine'
            r.ms = (time.perf_counter() - t) * 1000; return r
        for k in outputs:
            v = sol.get(self.key(h, k))
            if v is None:
                r.values[k] = 'MISSING'; r.flags[k] = 'missing:not-computed (possible circular reference)'; continue
            x = v.value[0, 0] if hasattr(v, 'value') else v
            e = norm_err(x) if type(x).__name__ == 'XlError' else None
            if e:
                r.values[k] = e; r.flags[k] = 'error:' + e
            else:
                if isinstance(x, (np.floating, np.integer)): x = float(x)
                if isinstance(x, np.bool_): x = bool(x)
                if isinstance(x, str) and x == '': x = ''
                r.values[k] = x
        r.ms = (time.perf_counter() - t) * 1000
        return r

    def close(self, h): pass


# --------------------------------------------------------------------------- C: LibreOffice headless
SOFFICE = os.environ.get('SOFFICE', '/Applications/LibreOffice.app/Contents/MacOS/soffice')
PROFILE_TEMPLATE = P1 / 'out' / 'lo_profile_template'


def ensure_profile_template():
    """Initialise a hardened LibreOffice user profile once; runs copy it (never share a live profile)."""
    if (PROFILE_TEMPLATE / 'user' / 'registrymodifications.xcu').exists() and (PROFILE_TEMPLATE / '.initialised').exists():
        return
    shutil.rmtree(PROFILE_TEMPLATE, ignore_errors=True)
    (PROFILE_TEMPLATE / 'user').mkdir(parents=True)
    shutil.copyfile(P1 / 'lo' / 'registrymodifications.xcu', PROFILE_TEMPLATE / 'user' / 'registrymodifications.xcu')
    with tempfile.TemporaryDirectory() as td:
        open(Path(td) / 'x.csv', 'w').write('1\n')
        subprocess.run([SOFFICE, f'-env:UserInstallation=file://{PROFILE_TEMPLATE}', '--headless', '--norestore',
                        '--nologo', '--nodefault', '--nolockcheck', '--convert-to', 'xlsx', '--outdir', td, str(Path(td) / 'x.csv')],
                       capture_output=True, timeout=120)
    # re-apply hardened settings (first start may rewrite the file)
    reg = (PROFILE_TEMPLATE / 'user' / 'registrymodifications.xcu').read_text()
    ours = (P1 / 'lo' / 'registrymodifications.xcu').read_text()
    items = re.findall(r'<item .*?</item>', ours, re.S)
    reg = reg.replace('</oor:items>', '\n'.join(items) + '\n</oor:items>')
    (PROFILE_TEMPLATE / 'user' / 'registrymodifications.xcu').write_text(reg)
    (PROFILE_TEMPLATE / '.initialised').write_text('ok')


class LibreOffice:
    name = 'C_libreoffice'

    def __init__(self, timeout=60):
        self.timeout = timeout

    def load(self, src, workdir):
        ensure_profile_template()
        wd = Path(workdir); prof = wd / 'lo_profile'
        shutil.copytree(PROFILE_TEMPLATE, prof)
        data = Path(src).read_bytes()
        import zipfile, io
        try:
            zipfile.ZipFile(io.BytesIO(data)).testzip(); xp.sheet_parts(data)
        except Exception as e:
            raise LoadError(f'not a readable xlsx package: {type(e).__name__}')
        h = dict(src_bytes=data, wd=wd, prof=prof, load_ms=0.0)
        t = time.perf_counter(); base = self.recalc(h, {}, [])
        h['load_ms'] = (time.perf_counter() - t) * 1000
        if base.engine_errors: raise LoadError('; '.join(base.engine_errors))
        return h

    def capabilities(self, h):
        return dict(functions='LibreOffice Calc built-ins', unsupported='reported as error values after recalculation')

    def recalc(self, h, overrides, outputs):
        import xlsx_inspect
        r = Result(); t = time.perf_counter()
        run = h['wd'] / f'run_{uuid.uuid4().hex[:8]}'; (run / 'o').mkdir(parents=True)
        inp = run / 'in.xlsx'
        try:
            inp.write_bytes(xp.apply_overrides(h['src_bytes'], {split(k): v for k, v in overrides.items()}) if overrides else h['src_bytes'])
        except (KeyError, ValueError) as e:
            r.engine_errors.append(f'override rejected: {e}')
            for k in outputs: r.values[k] = 'ENGINE_ERROR'; r.flags[k] = 'error:override'
            return r
        cmd = [SOFFICE, f"-env:UserInstallation=file://{h['prof']}", '--headless', '--norestore', '--nologo', '--nodefault',
               '--nolockcheck', '--convert-to', 'xlsx:Calc MS Excel 2007 XML', '--outdir', str(run / 'o'), str(inp)]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)  # no shell
        try:
            out, err = p.communicate(timeout=self.timeout)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL); p.communicate()
            r.engine_errors.append(f'timeout after {self.timeout}s (process group killed)')
            for k in outputs: r.values[k] = 'TIMEOUT'; r.flags[k] = 'error:timeout'
            shutil.rmtree(run, ignore_errors=True); return r
        res = run / 'o' / 'in.xlsx'
        if p.returncode != 0 or not res.exists():
            r.engine_errors.append(f'soffice rc={p.returncode}: {err.decode(errors="ignore")[:200]}')
            for k in outputs: r.values[k] = 'ENGINE_ERROR'; r.flags[k] = 'error:engine'
            shutil.rmtree(run, ignore_errors=True); return r
        if outputs:
            xlsx_inspect.main(str(res), str(run / 'o.json'))
            d = json.load(open(run / 'o.json'))
            cells = {(s['name'], c['ref']): c for s in d['sheets'] for c in s['cells']}
            for k in outputs:
                c = cells.get(split(k))
                if c is None: r.values[k] = None; continue
                if c['type'] == 'e': r.values[k] = c['value']; r.flags[k] = 'error:' + str(c['value'])
                else: r.values[k] = c['value']
        shutil.rmtree(run, ignore_errors=True)
        r.ms = (time.perf_counter() - t) * 1000
        return r

    def close(self, h):
        shutil.rmtree(h['prof'], ignore_errors=True)


ENGINES = {'A_prototype': Prototype, 'B_formulas': FormulasLib, 'C_libreoffice': LibreOffice}

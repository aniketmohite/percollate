"""Phase-0 feasibility prototype: a tiny Excel formula evaluator over the JSON produced by xlsx_inspect.py.
Supports a deliberately small, explicit function allowlist; anything else raises Unsupported.
Not application code."""
import json, re, math

class Unsupported(Exception): pass
class XLError(Exception):
    def __init__(self, code): self.code = code; super().__init__(code)

TOK = re.compile(r"""\s*(?:
 (?P<str>"(?:[^"]|"")*")|
 (?P<ref>(?:(?:'(?:[^']|'')+'|[A-Za-z_][\w.]*)!)?\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?)(?![\w(])|
 (?P<num>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|
 (?P<bool>TRUE|FALSE)(?![\w(])|
 (?P<func>[A-Za-z_][\w.]*)\(|
 (?P<name>[A-Za-z_][\w.]*)|
 (?P<op><=|>=|<>|[-+*/^&=<>%(),:])
)""", re.X)

def col2num(c):
    n = 0
    for ch in c: n = n * 26 + ord(ch) - 64
    return n

def num2col(n):
    s = ''
    while n: n, r = divmod(n - 1, 26); s = chr(65 + r) + s
    return s

def tokenize(f):
    pos, out = 0, []
    while pos < len(f):
        if f[pos].isspace(): pos += 1; continue
        m = TOK.match(f, pos)
        if not m or m.end() == pos: raise Unsupported(f'tokenize error at {f[pos:]!r}')
        kind = m.lastgroup; out.append((kind, m.group(kind))); pos = m.end()
    return out

class Parser:
    def __init__(self, toks): self.t = toks; self.i = 0
    def peek(self): return self.t[self.i] if self.i < len(self.t) else (None, None)
    def take(self, v=None):
        k = self.peek()
        if v is not None and k[1] != v: raise Unsupported(f'expected {v} got {k}')
        self.i += 1; return k
    def parse(self):
        e = self.comparison()
        if self.i != len(self.t): raise Unsupported(f'trailing tokens {self.t[self.i:]}')
        return e
    def comparison(self):
        l = self.concat()
        while self.peek()[1] in ('=', '<>', '<', '>', '<=', '>='):
            op = self.take()[1]; l = ('bin', op, l, self.concat())
        return l
    def concat(self):
        l = self.additive()
        while self.peek()[1] == '&':
            self.take(); l = ('bin', '&', l, self.additive())
        return l
    def additive(self):
        l = self.mult()
        while self.peek()[1] in ('+', '-'):
            op = self.take()[1]; l = ('bin', op, l, self.mult())
        return l
    def mult(self):
        l = self.power()
        while self.peek()[1] in ('*', '/'):
            op = self.take()[1]; l = ('bin', op, l, self.power())
        return l
    def power(self):
        l = self.unary()
        while self.peek()[1] == '^':
            self.take(); l = ('bin', '^', l, self.unary())
        return l
    def unary(self):  # Excel: unary minus binds tighter than ^
        if self.peek()[1] in ('-', '+'):
            op = self.take()[1]; e = self.unary()
            return ('neg', e) if op == '-' else e
        e = self.primary()
        while self.peek()[1] == '%': self.take(); e = ('bin', '/', e, ('num', 100.0))
        return e
    def primary(self):
        k, v = self.take()
        if k == 'num': return ('num', float(v))
        if k == 'str': return ('str', v[1:-1].replace('""', '"'))
        if k == 'bool': return ('num', 1.0 if v == 'TRUE' else 0.0)
        if k == 'ref': return ('ref', v)
        if k == 'name': return ('name', v)
        if k == 'func':
            args = []
            if self.peek()[1] != ')':
                args.append(self.comparison())
                while self.peek()[1] == ',': self.take(); args.append(self.comparison())
            self.take(')'); return ('func', v.upper(), args)
        if v == '(':
            e = self.comparison(); self.take(')'); return e
        raise Unsupported(f'unexpected token {k}:{v}')

def irr(cfs, guess=0.1):
    cfs = [c for c in cfs if isinstance(c, (int, float))]
    if not (any(c < 0 for c in cfs) and any(c > 0 for c in cfs)): raise XLError('#NUM!')
    f = lambda r: sum(c / (1 + r) ** i for i, c in enumerate(cfs))
    r = guess
    for _ in range(100):  # Newton
        d = sum(-i * c / (1 + r) ** (i + 1) for i, c in enumerate(cfs))
        if d == 0: break
        nr = r - f(r) / d
        if abs(nr - r) < 1e-12: return nr
        r = nr
        if r <= -0.999999: break
    lo, hi = -0.99, 10.0  # bisection fallback
    if f(lo) * f(hi) > 0: raise XLError('#NUM!')
    for _ in range(300):
        mid = (lo + hi) / 2
        if f(lo) * f(mid) <= 0: hi = mid
        else: lo = mid
    return (lo + hi) / 2

class Workbook:
    FUNCS = {'SUM', 'MIN', 'MAX', 'AVERAGE', 'IF', 'INDEX', 'IRR', 'NPV', 'ABS', 'ROUND', 'AND', 'OR', 'IFERROR', 'COUNT'}
    def __init__(self, path):
        d = json.load(open(path))
        self.cells = {}
        self.sheetnames = [s['name'] for s in d['sheets']]
        for s in d['sheets']:
            for c in s['cells']:
                self.cells[(s['name'], c['ref'])] = c
        self.names = {n['name'].upper(): n['ref'] for n in d['definedNames']}
        self.overrides = {}; self.cache = {}; self.stack = []; self.ast = {}; self.deps = {}
    def set(self, sheet, ref, val):
        self.overrides[(sheet, ref)] = val; self.cache.clear()
    def parse_ref(self, ref, cursheet):
        if '!' in ref:
            sh, a = ref.rsplit('!', 1); sh = sh[1:-1].replace("''", "'") if sh.startswith("'") else sh
        else:
            sh, a = cursheet, ref
        if sh not in self.sheetnames: raise XLError('#REF!')
        a = a.replace('$', '')
        if ':' in a:
            p, q = a.split(':')
            (c1, r1), (c2, r2) = [re.match(r'([A-Z]+)(\d+)', x).groups() for x in (p, q)]
            return sh, (col2num(c1), int(r1), col2num(c2), int(r2))
        c, r = re.match(r'([A-Z]+)(\d+)', a).groups()
        return sh, (col2num(c), int(r))
    def value(self, sheet, ref):
        key = (sheet, ref)
        if key in self.overrides: return self.overrides[key]
        if key in self.cache: return self.cache[key]
        c = self.cells.get(key)
        if c is None: return None
        if c['formula'] is None: return c['value']
        if key in self.stack: raise XLError('CIRCULAR:' + '->'.join(f'{s}!{r}' for s, r in self.stack + [key]))
        self.stack.append(key)
        try:
            if key not in self.ast: self.ast[key] = Parser(tokenize(c['formula'])).parse()
            v = self.ev(self.ast[key], sheet, key)
            if isinstance(v, list): v = v[0][0]
        except XLError as e:
            if e.code.startswith('CIRCULAR'): raise
            v = e
        finally:
            self.stack.pop()
        self.cache[key] = v
        return v
    def rng(self, sheet, box, owner):
        c1, r1, c2, r2 = box
        out = []
        for r in range(r1, r2 + 1):
            row = []
            for c in range(c1, c2 + 1):
                ref = f'{num2col(c)}{r}'
                if owner: self.deps.setdefault(owner, set()).add((sheet, ref))
                row.append(self.value(sheet, ref))
            out.append(row)
        return out
    def ev(self, n, sheet, owner=None):
        t = n[0]
        if t in ('num', 'str'): return n[1]
        if t == 'ref' or t == 'name':
            ref = n[1]
            if t == 'name':
                if ref.upper() not in self.names: raise XLError('#NAME?')
                ref = self.names[ref.upper()]
            sh, a = self.parse_ref(ref, sheet)
            if len(a) == 4: return self.rng(sh, a, owner)
            r = f'{num2col(a[0])}{a[1]}'
            if owner: self.deps.setdefault(owner, set()).add((sh, r))
            v = self.value(sh, r)
            if isinstance(v, XLError): raise v
            return v
        if t == 'neg': return -self.num(self.ev(n[1], sheet, owner))
        if t == 'bin':
            op = n[1]; a = self.ev(n[2], sheet, owner); b = self.ev(n[3], sheet, owner)
            if op == '&': return f'{self.s(a)}{self.s(b)}'
            if op in ('=', '<>', '<', '>', '<=', '>='):
                a, b = self.scalar(a), self.scalar(b)
                a = 0.0 if a is None else a; b = 0.0 if b is None else b
                return {'=': a == b, '<>': a != b, '<': a < b, '>': a > b, '<=': a <= b, '>=': a >= b}[op]
            a, b = self.num(a), self.num(b)
            if op == '+': return a + b
            if op == '-': return a - b
            if op == '*': return a * b
            if op == '/':
                if b == 0: raise XLError('#DIV/0!')
                return a / b
            if op == '^': return a ** b
        if t == 'func':
            name, args = n[1], n[2]
            if name not in self.FUNCS: raise Unsupported(f'function {name}')
            if name == 'IF':
                c = self.ev(args[0], sheet, owner)
                if self.truthy(c): return self.ev(args[1], sheet, owner) if len(args) > 1 else True
                return self.ev(args[2], sheet, owner) if len(args) > 2 else False
            if name == 'IFERROR':
                try: return self.ev(args[0], sheet, owner)
                except XLError: return self.ev(args[1], sheet, owner)
            vals = [self.ev(a, sheet, owner) for a in args]
            if name == 'INDEX':
                arr = vals[0]; r = int(self.num(vals[1])); c = int(self.num(vals[2])) if len(vals) > 2 else 1
                if not isinstance(arr, list): raise XLError('#VALUE!')
                if len(arr) == 1 and len(vals) == 2: r, c = 1, r
                if r < 1 or c < 1 or r > len(arr) or c > len(arr[0]): raise XLError('#REF!')
                return arr[r - 1][c - 1]
            flat = []
            for v in vals:
                if isinstance(v, list):
                    for row in v:
                        for x in row:
                            if isinstance(x, XLError): raise x
                            if isinstance(x, (int, float)) and not isinstance(x, bool): flat.append(float(x))
                else: flat.append(self.num(v))
            if name == 'SUM': return sum(flat)
            if name == 'MIN': return min(flat) if flat else 0.0
            if name == 'MAX': return max(flat) if flat else 0.0
            if name == 'COUNT': return float(len(flat))
            if name == 'AVERAGE':
                if not flat: raise XLError('#DIV/0!')
                return sum(flat) / len(flat)
            if name == 'IRR': return irr(flat if not isinstance(vals[0], list) else [x for row in vals[0] for x in row if isinstance(x, (int, float))])
            if name == 'NPV': r = flat[0]; return sum(c / (1 + r) ** (i + 1) for i, c in enumerate(flat[1:]))
            if name == 'ABS': return abs(flat[0])
            if name == 'ROUND': return round(flat[0], int(flat[1]))
            if name == 'AND': return all(flat)
            if name == 'OR': return any(flat)
        raise Unsupported(str(n))
    def scalar(self, v):
        if isinstance(v, list): return v[0][0]
        return v
    def s(self, v):
        v = self.scalar(v)
        return '' if v is None else (('%g' % v) if isinstance(v, float) else str(v))
    def num(self, v):
        v = self.scalar(v)
        if v is None or v == '':
            if v == '': raise XLError('#VALUE!')
            return 0.0
        if isinstance(v, bool): return float(v)
        if isinstance(v, (int, float)): return float(v)
        try: return float(v)
        except Exception: raise XLError('#VALUE!')
    def truthy(self, v):
        v = self.scalar(v)
        if isinstance(v, str): raise XLError('#VALUE!')
        return bool(v)

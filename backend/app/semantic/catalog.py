"""Supported financial concepts (none is mandatory). Patterns are matched against labels, headers, defined names and
comments of cells. Generic: no workbook-specific locations. Concepts that are easily confused carry explicit exclusions
(e.g. equity vs project IRR, target return vs calculated IRR, CUF vs DC/AC ratio)."""
import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Concept:
    id: str
    name: str
    role: str                       # input | output | series
    patterns: tuple
    excludes: tuple = ()
    kind: str = 'number'            # percent | power | tariff | currency | years | ratio | energy | number
    lo: float | None = None         # plausibility bounds on the normalised value
    hi: float | None = None
    functions: frozenset = frozenset()   # for outputs: functions expected in the formula
    weak: tuple = ()                # weaker patterns (lower score)
    weak_unit: object = None        # a weak match only counts if the unit text matches this pattern
    derived_ok: bool = False        # a calculated cell is a normal representation (e.g. total cost)


def _p(*xs):
    return tuple(re.compile(x, re.I) for x in xs)


IRR_FN = frozenset({'IRR', 'XIRR', 'MIRR'})
CONCEPTS = [
    Concept('capacity_ac_mw', 'Project capacity', 'input', _p(r'\b(contracted|installed|plant|project|bid|nameplate)\s+capacity\b', r'^capacity\b', r'\bcapacity\s*\(?\s*mw'),
            _p(r'factor|utili[sz]|dc\s*/\s*ac|ratio|multipl|charge|cost|\bper\b|/\s*mw'), 'power', 0.1, 50_000),
    Concept('tariff', 'Electricity tariff', 'input', _p(r'\btariff\b', r'\b(ppa|power purchase|levelised|levelized|bid|energy|electricity)\s+(rate|price|tariff)\b'),
            _p(r'escalat|index|target|irr|trading|ceiling|year\s*\d|at\s+target'), 'tariff', 0.01, 500, weak=_p(r'^price$', r'\bprice\b(?!.*escal)'),
            weak_unit=re.compile(r'/\s*[km]wh|per\s+[km]wh', re.I)),
    Concept('cuf', 'Capacity utilisation factor / PLF', 'input', _p(r'\bcuf\b', r'capacity\s+utili[sz]ation', r'\bplf\b', r'plant\s+load\s+factor', r'capacity\s+factor'),
            _p(r'multipl|scenario\s+table|(?<!load )(?<!capacity )\bfactor\b|selected'), 'percent', 0.03, 0.7),
    Concept('degradation', 'Generation degradation', 'input', _p(r'degradation', r'output\s+decline', r'annual\s+decline'),
            _p(r'factor$'), 'percent', 0.0, 0.05),
    Concept('capex_total', 'Total capital expenditure', 'input', _p(r'total\s+(project\s+)?(cost|capex)', r'^(project\s+)?capex$', r'capital\s+(cost|expenditure)\b(?!.*per)', r'^total\s+capex'),
            _p(r'per\s*mw|/\s*mw|lakh/|multipl|subtotal|contingency|o&m|opex'), 'currency', 0, None, derived_ok=True),
    Concept('capex_per_mw', 'Capital expenditure per MW', 'input', _p(r'(capex|capital|epc|project\s+cost)[^\n]*(per\s*mw|/\s*mw)', r'all-in\s+capex', r'^capex$'),
            _p(r'multipl|o&m|opex'), 'currency', 0, None),
    Concept('opex_year1', 'Operating expenditure (year 1)', 'input', _p(r'\bo\s*&\s*m\b(?!.*(escal|inflat|index))', r'\bopex\b(?!.*(escal|inflat|index))', r'operating\s+(cost|expense)(?!.*(escal|inflat))'),
            _p(r'escal|inflat|index|growth'), 'currency', 0, None),
    Concept('opex_escalation', 'Opex escalation', 'input', _p(r'(o\s*&\s*m|opex|operating)[^\n]*(escalat|inflat|index)'), (), 'percent', 0.0, 0.2),
    Concept('insurance', 'Insurance expense', 'input', _p(r'insurance'), (), 'number', 0, None),
    Concept('ppa_term', 'PPA duration', 'input', _p(r'\bppa\s+(term|tenure|period|duration)', r'contract\s+(term|period|duration)'), (), 'years', 1, 60),
    Concept('project_life', 'Project lifetime', 'input', _p(r'(project|operating|useful|economic|plant)\s+life\b', r'^tenure$'), _p(r'deprec|loan|debt'), 'years', 1, 80),
    Concept('debt_amount', 'Debt amount', 'input', _p(r'^(senior\s+)?(debt|loan)(\s+amount)?$', r'debt\s+(sized|amount)', r'loan\s+amount'),
            _p(r'share|ratio|service|rate|tenor|tenure|repay|interest|dscr|opening|closing|drawdown|%'), 'currency', 0, None, derived_ok=True),
    Concept('debt_share', 'Debt share (gearing)', 'input', _p(r'gearing', r'debt\s+(share|ratio|%|percentage)', r'leverage', r'debt\s*:\s*equity'),
            _p(r'interest|\brate\b|coupon|service|repay|tenor|\bfees?\b|dscr|cover'), 'percent', 0.0, 1.0),        # "Interest Rate on Term Debt %" is not gearing
    Concept('interest_rate', 'Interest rate', 'input', _p(r'interest\s+rate', r'lending\s+rate', r'cost\s+of\s+debt', r'all-in\s+interest', r'coupon'),
            _p(r'during\s+construction|idc|cover'), 'percent', 0.0, 0.4),
    Concept('loan_tenor', 'Loan tenure', 'input', _p(r'(loan|debt)\s+(tenor|tenure|life|term|period)', r'repayment\s+(period|years|tenor)'), (), 'years', 1, 40),
    Concept('tax_rate', 'Tax rate', 'input', _p(r'\b(corporate\s+|effective\s+|income\s+)?tax(\s+rate)?$', r'tax\s+rate'), _p(r'pbt|pat|after|before|cash'), 'percent', 0.0, 0.6),
    Concept('discount_rate', 'Discount rate', 'input', _p(r'discount\s+rate', r'\bwacc\b', r'hurdle\s+rate'), (), 'percent', 0.0, 0.4),
    Concept('target_return', 'Target financial return', 'input', _p(r'target\s+(equity\s+|project\s+)?(irr|return)', r'required\s+(return|irr)', r'hurdle\s+irr'), (), 'percent', 0.0, 0.6),
    Concept('annual_generation', 'Annual generation', 'series', _p(r'(net|gross|annual)?\s*generation', r'energy\s+(mu|gwh|mwh|sold|output)', r'^energy\b'), _p(r'profile$|cost'), 'energy'),
    Concept('revenue', 'Revenue', 'series', _p(r'^revenue', r'\brevenue\b', r'sales\s+revenue', r'income\s+from\s+(sale|power)'), _p(r'margin|share|%'), 'currency'),
    Concept('ebitda', 'EBITDA', 'series', _p(r'\bebitda\b'), _p(r'margin|%'), 'currency'),
    Concept('project_cash_flow', 'Project cash flow', 'series', _p(r'project\s+(cash\s*flow|cf)', r'unlevered\s+(free\s+)?cash\s*flow', r'\bfcff\b'), (), 'currency'),
    Concept('equity_cash_flow', 'Equity cash flow', 'series', _p(r'equity\s+(cash\s*flow|cf|flow)', r'cash\s*flow\s+to\s+equity', r'\bfcfe\b', r'(?<!un)levered\s+(free\s+)?cash\s*flow'), (), 'currency'),
    Concept('project_irr', 'Project IRR', 'output', _p(r'project\s+irr', r'unlevered\s+irr', r'\bfirr\b', r'project\s+xirr'), _p(r'target|hurdle|required|equity'), 'percent', -1, 1, IRR_FN),
    Concept('equity_irr', 'Equity IRR', 'output', _p(r'equity\s+(irr|xirr)', r'(?<!un)levered\s+irr', r'\beirr\b', r'irr\s+to\s+equity'), _p(r'target|hurdle|required|project'), 'percent', -1, 1, IRR_FN),
    Concept('min_dscr', 'Minimum DSCR', 'output', _p(r'min(imum)?\.?\s+dscr', r'dscr\s*\(?\s*min'), (), 'ratio', 0, 20, frozenset({'MIN'})),
    Concept('avg_dscr', 'Average DSCR', 'output', _p(r'(avg|average)\.?\s+dscr', r'dscr\s*\(?\s*(avg|average)'), (), 'ratio', 0, 20, frozenset({'AVERAGE'})),
    Concept('npv', 'Net present value', 'output', _p(r'\bnpv\b', r'net\s+present\s+value', r'\bxnpv\b'), _p(r'factor'), 'currency', None, None, frozenset({'NPV', 'XNPV'})),
]
BY_ID = {c.id: c for c in CONCEPTS}
GENERIC_IRR = re.compile(r'^\s*(irr|xirr|internal\s+rate\s+of\s+return)\b', re.I)

CURRENCY = [(re.compile(r'₹|\binr\b|\brs\.?\b|rupee', re.I), 'INR'), (re.compile(r'\$|\busd\b', re.I), 'USD'), (re.compile(r'€|\beur\b', re.I), 'EUR'),
            (re.compile(r'£|\bgbp\b', re.I), 'GBP'), (re.compile(r'¢|\bcents?\b', re.I), 'cents')]
SCALE = [(re.compile(r'\blakh', re.I), 'lakh'), (re.compile(r'\b(cr|crore)s?\b', re.I), 'crore'), (re.compile(r'\b(mn|million)\b', re.I), 'million'),
         (re.compile(r'\b(bn|billion)\b', re.I), 'billion')]
UNITS = [(re.compile(r'/\s*kwh|per\s+kwh', re.I), 'per kWh'), (re.compile(r'/\s*mwh|per\s+mwh', re.I), 'per MWh'), (re.compile(r'\bmwp\b', re.I), 'MWp'),
         (re.compile(r'\bkwp?\b|\bkw\s*\(?ac\)?', re.I), 'kW'), (re.compile(r'\bgwp?\b', re.I), 'GW'), (re.compile(r'\bpaise\b', re.I), 'paise'),
         (re.compile(r'\bmw\b', re.I), 'MW'), (re.compile(r'\bmu\b', re.I), 'MU'), (re.compile(r'\bgwh\b', re.I), 'GWh'), (re.compile(r'%|percent', re.I), '%'),
         (re.compile(r'\b(yrs?|years?)\b', re.I), 'years'), (re.compile(r'\bbps\b', re.I), 'bps'), (re.compile(r'\bx\b'), 'x')]


def detect_units(text: str) -> dict:
    out = {}
    for rx, v in CURRENCY:
        if rx.search(text): out['currency'] = v; break
    for rx, v in SCALE:
        if rx.search(text): out['scale'] = v; break
    for rx, v in UNITS:
        if rx.search(text): out['unit'] = v; break
    return out

"""Generic catalogue of renewable-energy tender requirements (no authority-, page- or clause-specific knowledge).

Each concept has trigger patterns matched against sentences, a value extractor, a unit, a category and what it affects.
A concept absent from a document is reported as missing (never invented). Values found at several places are compared;
disagreement becomes a conflict for the user to resolve.
"""
import re
from dataclasses import dataclass, field
from typing import Callable

WORD_NUM = {'zero': 0, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10,
            'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15, 'sixteen': 16, 'seventeen': 17, 'eighteen': 18,
            'nineteen': 19, 'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50, 'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90,
            'hundred': 100}
SCALE = {'lakh': 1e5, 'lakhs': 1e5, 'lac': 1e5, 'lacs': 1e5, 'crore': 1e7, 'crores': 1e7, 'cr': 1e7, 'million': 1e6, 'thousand': 1e3}
CUR = r'(?:INR|Rs\.?|₹|Rupees)'


def words_to_number(text: str) -> float | None:
    """'Eight Lakh' -> 800000; 'Twenty Five' -> 25; 'One Lakh' -> 100000. None if no number words."""
    toks = re.findall(r'[a-z]+', text.lower().replace('-', ' '))
    total, cur, seen = 0.0, 0.0, False
    for t in toks:
        if t in WORD_NUM:
            seen = True
            if t == 'hundred': cur = (cur or 1) * 100
            else: cur += WORD_NUM[t]
        elif t in SCALE and seen:
            total += (cur or 1) * SCALE[t]; cur = 0
        elif t in ('and',): continue
        elif seen: break
    return (total + cur) if seen else None


def parse_amount(num: str, scale: str | None) -> float:
    v = float(num.replace(',', ''))
    return v * SCALE.get((scale or '').lower().rstrip('.'), 1)


@dataclass
class Found:
    value: object
    unit: str | None
    span: tuple[int, int]               # character span of the value inside the sentence
    detail: dict = field(default_factory=dict)


# ------------------------------------------------------------------ value extractors (sentence -> Found | None)
def _after(sentence: str, trig: re.Match, rx: re.Pattern, window: int = 220):
    seg = sentence[trig.start(): trig.end() + window]
    m = rx.search(seg)
    return (m, trig.start()) if m else (None, 0)


MONEY_PER_MW = re.compile(CUR + r'\s*([\d,]+(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|cr\.?)?\s*(?:/|per)\s*-?\s*(MW|MWp|MWac)\b(?!\s*(?:/|per)\s*(?:day|week|month|year|annum))', re.I)
MONEY = re.compile(CUR + r'\s*([\d,]+(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|cr\.?)?(?!\s*(?:/|per)\s*(?:MW|kWh))', re.I)
WORDS_IN_PARENS = re.compile(r'\((?:Indian\s+)?Rupees?\s+([A-Za-z\s-]+?)\s*(?:Only)?\s*(?:/|per|\))', re.I)
TARIFF = re.compile(CUR + r'\s*(\d+(?:\.\d+)?)\s*(?:/|per)\s*kWh', re.I)
MW = re.compile(r'(?<![\d.])(\d{1,5}(?:,\d{3})*(?:\.\d+)?)\s*(MW|MWac|MWp|GW|GWac|GWp)\b', re.I)
PCT = re.compile(r'(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*(?:%|percent|per\s*cent)', re.I)
DURATION = re.compile(r'(?<![\d.])(\d{1,3})\s*(?:\(\s*[A-Za-z\s-]+\)\s*)?(years?|months?|days?|minutes?|hours?)\b', re.I)
WORD_DURATION = re.compile(r'\b([a-z]+(?:[\s-][a-z]+)?)\s*\(\s*(\d{1,3})\s*\)\s*(years?|months?|days?|minutes?)', re.I)


MONEY_PER_MW_NOCUR = re.compile(r'(?<![\d,.])(\d{1,2}(?:,\d{2})+,\d{3}|\d{1,3}(?:,\d{3})+)\s*(?:/|per)\s*-?\s*(MW|MWp|MWac)\b(?!\s*(?:/|per)\s*(?:day|week|month|year|annum))', re.I)


def money_per_mw(sentence, trig):
    m, base = _after(sentence, trig, MONEY_PER_MW)
    no_cur = False
    if not m:                                       # e.g. a rupee sign OCR could not read: an Indian-grouped amount per MW is still money
        m, base = _after(sentence, trig, MONEY_PER_MW_NOCUR)
        if not m: return None
        no_cur = True
    v = parse_amount(m.group(1), None if no_cur else m.group(2))
    det = {'raw': m.group(0), **({'currency_not_recognised': True} if no_cur else {})}
    between = sentence[trig.end(): base + m.start()]
    if re.search(r'\d[\d,. ]{2,}', between):              # another (unparsed) number sits between the term and this amount
        det['skipped_number'] = re.search(r'\d[\d,. ]{2,}', between).group(0).strip()
    w = WORDS_IN_PARENS.search(sentence[base + m.end(): base + m.end() + 120])
    if w:
        wv = words_to_number(w.group(1))
        if wv is not None:
            det['words_value'] = wv
            if abs(wv - v) > 1e-6: det['words_disagree'] = True
    if re.search(r'\+\s*(applicable\s+)?(taxes|GST)|plus\s+(applicable\s+)?(taxes|GST)|exclusive of (taxes|GST)', sentence[base:base + m.end() + 200], re.I):
        det['plus_taxes'] = True
    return Found(v, 'INR/MW', (base + m.start(), base + m.end()), det)


def money(sentence, trig):
    m, base = _after(sentence, trig, MONEY, 160)
    if not m: return None
    det = {'raw': m.group(0)}
    if re.search(r'\+\s*(applicable\s+)?(taxes|GST)|plus\s+(applicable\s+)?(taxes|GST)', sentence[base + m.end(): base + m.end() + 60], re.I): det['plus_taxes'] = True
    return Found(parse_amount(m.group(1), m.group(2)), 'INR', (base + m.start(), base + m.end()), det)


def tariff(sentence, trig):
    m, base = _after(sentence, trig, TARIFF, 160)
    return Found(float(m.group(1)), 'INR/kWh', (base + m.start(), base + m.end()), {'raw': m.group(0)}) if m else None


def mw(sentence, trig, window=160):
    """A capacity in MW; GW is converted (x1000) and the original text is kept."""
    m, base = _after(sentence, trig, MW, window)
    if not m: return None
    v = float(m.group(1).replace(',', ''))
    det = {'raw': m.group(0)}
    if m.group(2).lower().startswith('gw'): v, det['converted_from'] = v * 1000, 'GW'
    return Found(v, 'MW', (base + m.start(), base + m.end()), det)


def pct(sentence, trig, window=160):
    m, base = _after(sentence, trig, PCT, window)
    return Found(float(m.group(1)), '%', (base + m.start(), base + m.end())) if m else None


def duration(unit_rx):
    def f(sentence, trig):
        seg = sentence[trig.start(): trig.end() + 220]
        for m in DURATION.finditer(seg):
            if re.match(unit_rx, m.group(2), re.I):
                return Found(int(m.group(1)), m.group(2).lower().rstrip('s') + 's', (trig.start() + m.start(), trig.start() + m.end()))
        return None
    return f


def decimals(sentence, trig):
    m = re.search(r'\b(one|two|three|four|1|2|3|4)\s+(?:places\s+of\s+decimal|decimal\s+places|digits\s+after\s+(?:the\s+)?decimal)', sentence, re.I)
    if not m: return None
    v = int(m.group(1)) if m.group(1).isdigit() else WORD_NUM[m.group(1).lower()]
    mode = 'truncate' if re.search(r'\bignored\b|\btruncat|\bdisregard', sentence, re.I) else 'round' if re.search(r'\brounded\b|\bround(ed)?\s+off', sentence, re.I) else None
    return Found(v, 'decimal places', m.span(), {'precision_mode': mode} if mode else {})


def precision_mode(sentence, trig):
    if re.search(r'\bignored\b|\btruncat|\bdisregard', sentence, re.I): return Found('truncate', None, trig.span())
    if re.search(r'\brounded\b|\bround(ed)?\s+off', sentence, re.I): return Found('round', None, trig.span())
    return None


def band_pct(sentence, trig):
    m = re.search(r'(?:L1|lowest)[^.;]{0,80}?\+\s*(\d+(?:\.\d+)?)\s*%', sentence, re.I) or \
        re.search(r'within\s+(\d+(?:\.\d+)?)\s*%\s+of\s+(?:the\s+)?(?:L1|lowest)', sentence, re.I)
    return Found(float(m.group(1)), '%', m.span()) if m else None


def capacity_factor(sentence, trig):
    m = re.search(r'(?<![\d.])(0\.\d+)\s*[xX×*]\s*(?:the\s+)?S\b', sentence) or re.search(r'(?<![\d.])(0\.\d+)\s*[xX×*]\s*(?:the\s+)?(?:total|cumulative)', sentence, re.I)
    if m: return Found(float(m.group(1)), 'fraction', m.span())
    m = re.search(r'(\d{1,3})\s*%\s+of\s+(?:the\s+)?(?:total|cumulative)\s+(?:techno-commercially\s+)?(?:qualified\s+|eligible\s+)?(?:bid\s+)?capacity', sentence, re.I)
    return Found(float(m.group(1)) / 100, 'fraction', m.span()) if m else None


def comparator_mw(sentence, trig):
    """'less than 50 MW' / 'greater than 50 MW' / 'not less than 50 MW' with the comparator kept (inclusivity matters)."""
    m = re.search(r'\b(not\s+less\s+than|less\s+than|greater\s+than\s+or\s+equal\s+to|greater\s+than|more\s+than|minimum\s+of|at\s+least)\s+(\d{1,5})\s*MW', sentence, re.I)
    if not m: return None
    c = re.sub(r'\s+', ' ', m.group(1).lower())
    inclusive = c in ('not less than', 'greater than or equal to', 'minimum of', 'at least', 'less than')   # "shall not be less than N" -> N allowed
    return Found(float(m.group(2)), 'MW', m.span(), {'comparator': c, 'inclusive_of_threshold': inclusive})


def partial_pct(kind):
    def f(sentence, trig):
        if kind == 'refuse':
            m = re.search(r'(lower|less)\s+than\s+(\d{1,3})\s*%', sentence, re.I)
            ok = m and re.search(r'option\s+to\s+refuse|may\s+refuse|can\s+refuse|refuse', sentence, re.I)
        else:
            m = re.search(r'(greater\s+than\s+or\s+equal\s+to|more\s+than|at\s+least|not\s+less\s+than)\s+(\d{1,3})\s*%', sentence, re.I)
            ok = m and re.search(r'mandatory|shall\s+(have\s+to|be\s+required\s+to)\s+accept|must\s+accept|bound\s+to\s+accept', sentence, re.I)
        return Found(float(m.group(2)), '%', m.span(), {'comparator': m.group(1).lower()}) if ok else None
    return f


def tie_break(sentence, trig):
    order = []
    for name, rx in (('time_stamp', r'time\s*-?\s*stamp|time\s+of\s+(the\s+)?(last\s+)?(quote|bid)|earlier\s+bid'),
                     ('financial_bid', r'lowest\s+in\s+(the\s+)?financial\s+bid|first[- ]round\s+tariff|financial\s+bid\s*\(electronic'),
                     ('capacity', r'(higher|larger)\s+(quoted\s+)?capacity'), ('lots', r'draw\s+of\s+lots|lottery')):
        m = re.search(rx, sentence, re.I)
        if m: order.append((m.start(), name))
    if not order: return None
    return Found([n for _, n in sorted(order)], None, (min(p for p, _ in order), min(p for p, _ in order) + 20))


def extension_trigger(sentence, trig):
    if not re.search(r'extension|extended', sentence, re.I): return None
    if re.search(r'zon(e|al)', sentence, re.I): return Found('zone_change', None, trig.span())
    if re.search(r'any\s+(bid|reduction|quote)|bid\s+(?:is\s+)?(received|placed|submitted)|new\s+bid|a\s+bid\s+is\s+made', sentence, re.I):
        return Found('any_bid', None, trig.span())
    return None


def presence(value):
    return lambda sentence, trig: Found(value, None, trig.span())


def decrement(sentence, trig):
    m = re.search(CUR + r'\s*(0\.\d+)\s*(?:/|per)?\s*(?:kWh)?', sentence, re.I)
    if m: return Found(float(m.group(1)), 'INR/kWh', m.span())
    m = re.search(r'(\d{1,2})\s*paise', sentence, re.I)
    return Found(int(m.group(1)) / 100, 'INR/kWh', m.span()) if m else None


@dataclass(frozen=True)
class Req:
    id: str
    name: str
    category: str                       # overview|technical|financial|eligibility|auction_rule|penalty|timeline|other
    triggers: tuple
    extract: Callable
    excludes: tuple = ()
    affects: str = 'information'        # eligibility|returns|both|information|auction
    rule_field: str | None = None       # AuctionRuleConfig field it feeds
    expect: str = 'usual'               # usual: report as missing when absent; optional: only when found
    plausible: tuple | None = None      # (lo, hi) for numeric sanity
    description: str = ''


def _rx(*xs):
    return tuple(re.compile(x, re.I) for x in xs)


CATALOG: list[Req] = [
    Req('tender_capacity_mw', 'Total tendered capacity', 'overview', _rx(r'\btotal\s+(?:contracted\s+)?capacity\s+(?:of|offered|tendered)\b', r'\baggregate\s+capacity\s+of\b',
        r'\b(?:procurement|tendered)\s+capacity\s+(?:is|of|shall\s+be|will\s+be)\b', r'\bcapacity\s+(?:to\s+be\s+procured|under\s+this\s+(?:tender|rfs))\b',
        r'\bcumulative\s+capacity\s+of\b(?=[^.]{0,40}MW)'), lambda s, t: mw(s, t, 60), _rx(r'quoted|shortlisted|eligible\s+for\s+award|bid\s+capacity|S\s*T\b'),
        'auction', 'tender_capacity_mw', plausible=(1, 100000)),
    Req('min_bid_mw', 'Minimum bid capacity', 'auction_rule', _rx(r'\bminimum\s+(?:quantum|capacity|bid\s+capacity)\b(?:\s+of)?(?:\s+contracted\s+capacity)?'),
        lambda s, t: mw(s, t, 80), _rx(r'project\s+selected|single\s+project|part\s+commission'), 'auction', 'min_bid_mw', plausible=(0.1, 10000)),
    Req('max_bid_mw', 'Maximum bid capacity', 'auction_rule', _rx(r'\bmaximum\s+(?:quantum|bid\s+capacity)\b', r'\bmaximum\s+capacity\s+(?:that\s+)?(?:can|may)\s+be\s+(?:quoted|bid)'),
        lambda s, t: mw(s, t, 80), (), 'auction', 'max_bid_mw', plausible=(0.1, 100000)),
    Req('capacity_step_mw', 'Bid capacity multiple', 'auction_rule', _rx(r'\bmultiples?\s+of\b(?=\s*\d[\d.]*\s*MW)'), lambda s, t: mw(s, t, 20),
        _rx(r'\bunit\b|inverter'), 'auction', 'capacity_step_mw', plausible=(0.1, 1000)),
    Req('tariff_decimals', 'Tariff precision (decimal places)', 'auction_rule', _rx(r'decimal'), decimals, (), 'auction', 'tariff_decimals', plausible=(0, 4)),
    Req('tariff_precision_mode', 'Treatment of extra tariff digits', 'auction_rule', _rx(r'(?:digits|places)\s+after\s+(?:the\s+)?(?:first\s+\w+\s+)?decimal'),
        precision_mode, (), 'auction', 'tariff_precision_mode'),
    Req('price_band_pct', 'Successful-bidder range above L1', 'auction_rule', _rx(r'\bL1\b|\blowest\s+tariff\b'), band_pct, (),
        'auction', 'price_band_pct', plausible=(0, 50)),
    Req('effective_capacity_factor', 'Capacity eligible for award (share of total bid capacity)', 'auction_rule',
        _rx(r'\b0\.\d+\s*[xX×*]\s*S\b', r'eligible\s+capacity|capacity\s+eligible\s+for\s+award', r'\d+\s*%\s+of\s+(?:the\s+)?(?:total|cumulative)\s+\w*\s*(?:bid\s+)?capacity'),
        capacity_factor, (), 'auction', 'effective_capacity_factor', plausible=(0.05, 1.0)),
    Req('eliminate_highest_before_auction', 'Highest-tariff bidder eliminated before the e-RA', 'auction_rule',
        _rx(r'(?:highest|lowest\s+ranked|H1)[^.]{0,120}(?:eliminat|not\s+be\s+(?:shortlisted|considered|eligible))', r'eliminat[^.]{0,80}(?:highest|H1|lowest\s+ranked)'),
        presence(True), (), 'auction', 'eliminate_highest_before_auction', expect='optional'),
    Req('elimination_skip_if_tied', 'No elimination when the highest tariff is tied', 'auction_rule',
        _rx(r'more\s+than\s+one\s+bidder\s+(?:is\s+)?ranked\s+as\s+"?H1|(?:tie|same\s+tariff)[^.]{0,60}highest[^.]{0,60}no\s+elimination'),
        lambda s, t: Found(True, None, t.span()) if re.search(r'no\s+elimination|not\s+be\s+eliminated', s, re.I) else None, (), 'auction',
        'elimination_skip_if_tied', expect='optional'),
    Req('elimination_capacity_cover', 'Elimination only if remaining capacity still covers the tender', 'auction_rule',
        _rx(r'elimination\s+will\s+take\s+place\s+subject\s+to|after\s+such\s+elimination\s+remains'),
        lambda s, t: Found(True, None, t.span(), {'pct': float(m.group(1))} if (m := re.search(r'(\d{1,3})\s*%\s+of\s+the\s+total\s+bid\s+capacity', s, re.I)) else {})
        if re.search(r'remains?\s+(?:more|greater)\s+than\s+the\s+tender', s, re.I) else None, (), 'auction', 'elimination_requires_capacity_cover', expect='optional'),
    Req('elimination_min_remaining_bidders', 'Minimum bidders remaining after elimination', 'auction_rule',
        _rx(r'minimum\s+number\s+of\s+(?:shortlisted\s+)?bidders'),
        lambda s, t: (lambda m: Found(int(m.group(1)), 'bidders', m.span()) if m else None)(re.search(r'remains?\s+(\d{1,2})\b', s[t.start():t.end() + 160])),
        (), 'auction', 'elimination_min_remaining_bidders', expect='optional', plausible=(1, 50)),
    Req('tie_break', 'Tie-break order (equal final tariff)', 'auction_rule', _rx(r'time\s*-?\s*stamp|time\s+of\s+quote|draw\s+of\s+lots'), tie_break,
        (), 'auction', 'tie_break'),
    Req('min_award_mw', 'Minimum project size (smallest single project that can be awarded)', 'auction_rule',
        _rx(r'capacity\s+of\s+(?:a\s+)?single\s+project', r'(?:no|any)\s+project[^.]{0,60}(?:less|smaller)\s+than', r'balance\s+(?:project\s+)?capacity\s+is\s+less\s+than'),
        comparator_mw, _rx(r'part\s+commission'), 'auction', 'min_award_mw', plausible=(0.1, 10000)),
    Req('partial_refuse_below_pct', 'Partial award may be refused below', 'auction_rule', _rx(r'partial\s+capacity'), partial_pct('refuse'), (),
        'auction', None, plausible=(0, 100)),
    Req('partial_mandatory_acceptance_pct', 'Partial award must be accepted at or above', 'auction_rule', _rx(r'partial\s+capacity'), partial_pct('mandatory'), (),
        'auction', 'partial_mandatory_acceptance_pct', plausible=(0, 100)),
    Req('tariff_ceiling', 'Tariff ceiling', 'auction_rule', _rx(r'\b(?:ceiling|maximum|upper)\s+(?:limit\s+of\s+)?tariff\b', r'\btariff\s+(?:ceiling|cap|upper\s+limit)\b',
        r'\bcap(?:ped)?\s+tariff\b'), tariff, _rx(r'historical'), 'both', 'tariff_ceiling', plausible=(0.1, 50),
        description='Not stated when absent: the absence is reported, never assumed.'),
    Req('era_decrement_inr', 'Minimum e-RA decrement', 'auction_rule', _rx(r'\bdecrement\b', r'(?:reduce|lower|reduction)[^.]{0,40}tariff[^.]{0,60}(?:at\s+least|minimum|by)'),
        decrement, (), 'auction', None, expect='optional', plausible=(0.0001, 1)),
    Req('era_initial_minutes', 'Initial e-RA duration', 'auction_rule', _rx(r'initial\s+(?:auction|bidding)\s+period'), duration(r'minute'), (), 'information', None, expect='optional'),
    Req('era_extension_minutes', 'e-RA auto-extension', 'auction_rule', _rx(r'auto(?:matic)?[\s-]*extension'), duration(r'minute'), (), 'information', None, expect='optional'),
    Req('era_extension_trigger', 'e-RA auto-extension trigger', 'auction_rule', _rx(r'auto(?:matic)?[\s-]*extension|extended\s+by|extension\s+(?:shall|will)\s+be'),
        extension_trigger, (), 'information', None, expect='optional'),
    Req('emd_per_mw', 'Earnest money deposit (bid security)', 'financial', _rx(r'earnest\s+money|\bEMD\b|bid\s+security'), money_per_mw,
        _rx(r'forfeit|encash'), 'both', None, plausible=(1, 1e9)),
    Req('pbg_per_mw', 'Performance bank guarantee', 'financial', _rx(r'performance\s+(?:bank\s+)?guarantee|\bPBG\b|performance\s+security'), money_per_mw,
        (), 'both', None, plausible=(1, 1e9)),
    Req('success_charge_per_mw', 'Success charges', 'financial', _rx(r'success\s+charges?|facilitation\s+(?:fee|charges?)'), money_per_mw,
        _rx(r'late|delay'), 'returns', None, expect='optional', plausible=(1, 1e9)),
    Req('net_worth_per_mw', 'Minimum net worth', 'eligibility', _rx(r'net[\s-]*worth'), money_per_mw, (), 'eligibility', None, plausible=(1, 1e10)),
    Req('trading_margin_inr_kwh', 'Trading margin', 'financial', _rx(r'trading\s+margin'), tariff, (), 'information', None, expect='optional', plausible=(0, 5)),
    Req('rfs_document_fee', 'Cost of tender document', 'financial', _rx(r'cost\s+of\s+(?:the\s+)?(?:RfS|tender|bid)\s+document|document\s+fee'), money, (),
        'information', None, expect='optional'),
    Req('bid_processing_fee', 'Bid processing fee', 'financial', _rx(r'(?:bid\s+)?processing\s+fee'), money, (), 'information', None, expect='optional'),
    Req('min_cuf_pct', 'Minimum declared CUF', 'technical', _rx(r'\bCUF\b|capacity\s+utili[sz]ation\s+factor'),
        lambda s, t: pct(s, t, 140) if re.search(r'(?:\bnot|\bno\s+case|\bnever)\b[^.]{0,25}less\s+than|minimum|at\s+least|≥|>=', s, re.I) else None,
        _rx(r'\+\s*\d+\s*%|tolerance|shortfall|excess|ultimate|voting'), 'returns', None, plausible=(1, 100)),
    Req('cuf_band', 'CUF tolerance band', 'technical', _rx(r'\+\s*\d+\s*%\s*(?:and|/|&)\s*[-–]\s*\d+\s*%'),
        lambda s, t: (lambda m: Found(f'+{m.group(1)}% / -{m.group(2)}%', None, m.span(), {'band_plus_pct': float(m.group(1)), 'band_minus_pct': -float(m.group(2))}) if m else None)(re.search(r'\+\s*(\d+)\s*%\s*(?:and|/|&)\s*[-–]\s*(\d+)\s*%', s)),
        (), 'returns', None, expect='optional'),
    Req('ppa_term_years', 'PPA term', 'overview', _rx(r'\b(?:PPA|power\s+purchase\s+agreement)\b[^.]{0,160}\b(?:period|term|tenure|duration)\b',
        r'\b(?:period|term|tenure|duration)\s+of\s+(?:the\s+)?(?:PPA|power\s+purchase\s+agreement)'), duration(r'year'),
        _rx(r'validity|bank\s+guarantee|lock[\s-]*in|experience'), 'returns', None, plausible=(1, 60)),
    Req('scsd_months', 'Scheduled commencement / commissioning period', 'timeline',
        _rx(r'scheduled\s+(?:commencement\s+of\s+supply|commercial\s+operation|commissioning)\s+date|\bSCSD\b|\bSCOD\b',
            r'\b(?:project|plant|capacity|projects)\s+shall\s+be\s+(?:fully\s+)?commissioned\s+within\b'), duration(r'month'),
        _rx(r'extension|delay|after\s+the\s+SCSD|from\s+the\s+SCSD|beyond'), 'returns', None, plausible=(1, 120)),
    Req('bid_validity_months', 'Bid validity', 'timeline', _rx(r'\b(?:bids?|offers?|response)\b[^.]{0,40}\bvalid(?:ity)?\b'), duration(r'month|day'),
        _rx(r'bank\s+guarantee|\bEMD\b|\bPBG\b'), 'information', None, expect='optional', plausible=(1, 36)),
    Req('financial_closure_months', 'Financial closure deadline', 'timeline', _rx(r'financial\s+closure'), duration(r'month'), _rx(r'extension|delay'),
        'information', None, expect='optional'),
    Req('almm_exemption', 'ALMM (approved list of models) requirement', 'technical', _rx(r'\bALMM\b[^.]{0,120}exempt|exempt[^.]{0,120}\bALMM\b'),
        presence('exempted'), (), 'returns', None, expect='optional'),
]
BY_ID = {r.id: r for r in CATALOG}

# Searches that must be reported when nothing is found (absence is information, never a default)
ABSENCE_TERMS = {'tariff_ceiling': ['ceiling tariff', 'maximum tariff', 'tariff cap', 'upper limit'],
                 'min_bid_mw': ['minimum quantum', 'minimum capacity'], 'emd_per_mw': ['earnest money', 'EMD', 'bid security'],
                 'pbg_per_mw': ['performance bank guarantee', 'PBG'], 'price_band_pct': ['L1 +', 'within x% of L1'],
                 'ppa_term_years': ['PPA term', 'PPA period'], 'min_cuf_pct': ['CUF not less than']}

NORMATIVE = re.compile(r'\b(?:shall|must|will\s+be|in\s+no\s+case|mandatory|required)\b', re.I)
CONDITION = re.compile(r'^(?:\(?[a-z0-9]{1,3}[.)]\s*)?(?:in\s+case\s+of|in\s+respect\s+of|for\s+(?:projects?|bidders?|capacity|units?|plants?)\b|where\b|if\b|unless\b|'
                       r'except\b|provided\s+that|however,?\s+for|for\s+the\s+purpose\s+of)|\b(?:in\s+case\s+of\s+projects?|for\s+projects?\s+(?:with|located|in|having)|'
                       r'except\s+(?:for|in)|unless\s+otherwise)\b', re.I)
ILLUSTRATIVE = re.compile(r'\b(?:for\s+e\.?g|e\.g\.|for\s+example|illustrat|example|scenario\s*-?\s*\d|assuming)\b', re.I)


# ------------------------------------------------------------------ summary tables ("label | value" rows)
# Many tenders state their key facts in a two-column summary table. pdf text joins such rows into one run-on "sentence", where
# prose patterns either miss the label ("Procurement capacity 500 MW") or are vetoed by a neighbouring row ("Bid validity" next
# to "PPA term"). Rows are therefore also read on their own: the label must match one of these patterns exactly (after
# normalisation), and the concept's own extractor reads the value cell. (pattern, confidence): a label that is only probably the
# concept (e.g. a bare "Capacity") gives medium confidence.
def _lbl(*xs, conf='high'):
    return [(re.compile(x, re.I), conf) for x in xs]


TABLE_LABELS: dict[str, list] = {
    'tender_capacity_mw': _lbl(r'(?:total\s+)?(?:procurement|tendered|tender|contracted|contract|aggregate)\s+capacity(?:\s+of\s+the\s+(?:tender|rfs))?',
                               r'total\s+(?:capacity|quantum)(?:\s+(?:tendered|offered|to\s+be\s+procured))?', r'capacity\s+(?:offered|tendered|to\s+be\s+procured|under\s+(?:this\s+)?(?:tender|rfs))',
                               r'(?:quantum|capacity)\s+of\s+(?:procurement|the\s+tender|the\s+rfs)')
                          + _lbl(r'(?:total\s+)?bid\s+capacity', r'capacity', r'quantum', conf='medium'),
    'min_bid_mw': _lbl(r'minimum\s+(?:bid|bid\s+(?:capacity|size|quantum)|capacity\s+per\s+(?:bid|bidder)|quantum(?:\s+per\s+bid(?:der)?)?|capacity\s+that\s+can\s+be\s+(?:quoted|bid))(?:\s+per\s+bidder)?'),
    'max_bid_mw': _lbl(r'maximum\s+(?:bid|bid\s+(?:capacity|size|quantum)|capacity\s+per\s+(?:bid|bidder)|quantum(?:\s+per\s+bid(?:der)?)?|capacity\s+that\s+can\s+be\s+(?:quoted|bid))(?:\s+per\s+bidder)?'),
    'capacity_step_mw': _lbl(r'(?:bid\s+)?(?:capacity\s+)?(?:increments?|steps?|multiples?)', r'bid\s+in\s+multiples\s+of'),
    'ppa_term_years': _lbl(r'(?:ppa|power\s+purchase\s+agreement)\s+(?:term|period|tenure|duration)', r'(?:term|period|tenure|duration)\s+of\s+(?:the\s+)?(?:ppa|power\s+purchase\s+agreement)'),
    'scsd_months': _lbl(r'(?:scheduled\s+)?commissioning\s+(?:deadline|period|schedule|timeline|date)', r'scheduled\s+commissioning', r'time\s+(?:limit\s+)?for\s+commissioning',
                        r'scsd', r'scod', r'scheduled\s+commencement\s+of\s+supply(?:\s+date)?'),
    'min_cuf_pct': _lbl(r'minimum\s+(?:declared\s+)?(?:annual\s+)?(?:cuf|capacity\s+utili[sz]ation\s+factor)', r'(?:declared\s+)?cuf\s+\(?minimum\)?'),
    'emd_per_mw': _lbl(r'(?:earnest\s+money(?:\s+deposit)?|emd|bid\s+security)'),
    'pbg_per_mw': _lbl(r'performance\s+(?:bank\s+)?(?:guarantee|security)|pbg'),
    'net_worth_per_mw': _lbl(r'(?:minimum\s+)?net[\s-]*worth'),
    'tariff_ceiling': _lbl(r'(?:tariff\s+(?:ceiling|cap|upper\s+limit)|(?:ceiling|maximum)\s+tariff)'),
}
# Rows stating that a value is absent ("Tariff ceiling | Not stated in the tender"): the absence itself is cited.
STATED_ABSENT = re.compile(r'^\s*(?:not\s+(?:stated|specified|applicable|provided|defined)|nil|none|no\s+(?:ceiling|cap|limit)|n\.?\s*a\.?)\b', re.I)
# Table labels naming the product (technology / grid connection), read by app.market.product.
PRODUCT_LABEL = re.compile(r'(?:technology|technology\s+type|project\s+type|type\s+of\s+(?:project|projects|technology|power)|nature\s+of\s+(?:the\s+)?projects?|product|category)', re.I)

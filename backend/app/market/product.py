"""Deterministic product normalisation for tenders and historical auctions: technology, grid connection and offtake.

"Solar photovoltaic, ISTS-connected", "ISTS-connected solar", "Solar PV (inter-state)" and "Solar (ISTS)" all normalise to
technology `solar`, connection `ISTS`, product `solar_ists`. Matching compares these normalised fields, never raw text, and
uses whole-word patterns only: a combination (solar + storage, wind-solar hybrid, FDRE / round-the-clock) is its own product and
is never folded into plain solar or wind. The original text is kept next to the normalised values; when the text names
contradictory connections, or no technology at all, the result says so (`uncertain`) instead of guessing.
"""
import re

# Whole-word patterns. "ess" and "pv" must be words: substrings such as "process", "less" or "Pvt" are not technologies.
TECH_PATTERNS = {
    'solar': re.compile(r'\b(?:solar|s?pv|photo[\s-]?voltaic)\b', re.I),
    'wind': re.compile(r'\bwind\b', re.I),
    'storage': re.compile(r'\b(?:b?ess|storage|batter(?:y|ies)|pumped[\s-]+hydro|psp)\b', re.I),
    'hybrid': re.compile(r'\bhybrid\b', re.I),
    'fdre': re.compile(r'\b(?:fdre|firm\s+and\s+dispatchable|round[\s-]+the[\s-]+clock|rtc|assured\s+peak|peak\s+power\s+supply)\b', re.I),
}
ISTS = re.compile(r'\b(?:ists|inter[\s-]?state)\b', re.I)
# Explicit state-network phrases. A bare "state" counts only inside a short category label such as "Solar (State)".
STATE_PHRASE = re.compile(r'\b(?:intra[\s-]?state|(?<!inter-)(?<!inter )(?<!inter)state[\s-]+(?:connected|transmission|grid|network)|in[\s-]?sts|stu)\b', re.I)
STATE_WORD = re.compile(r'(?<!inter-)(?<!inter )(?<!inter)\bstate\b', re.I)
CNI = re.compile(r'c\s*&\s*i\b|\bcommercial\s*(?:and|&)\s*industrial\b|\bopen\s+access\b|\bcaptive\b', re.I)

SHORT_LABEL = 60          # a category cell, not a sentence


def normalize_product(text: str | None, short_label: bool | None = None) -> dict:
    """Normalised product of a tender or auction description. Fields: original, technology (solar | wind | solar_storage |
    wind_storage | storage | hybrid | fdre | None), connection ('ISTS' | 'state' | None), offtake ('C&I' | None), product
    (e.g. 'solar_ists'), uncertain (bool) and reasons (why it is uncertain)."""
    original = '' if text is None else str(text)
    t = original.strip()
    short = len(t) <= SHORT_LABEL if short_label is None else short_label
    found = {k for k, rx in TECH_PATTERNS.items() if rx.search(t)}
    reasons = []
    if 'fdre' in found: tech = 'fdre'
    elif 'hybrid' in found or {'solar', 'wind'} <= found: tech = 'hybrid'
    elif 'storage' in found and 'solar' in found: tech = 'solar_storage'
    elif 'storage' in found and 'wind' in found: tech = 'wind_storage'
    elif 'storage' in found: tech = 'storage'
    elif 'solar' in found: tech = 'solar'
    elif 'wind' in found: tech = 'wind'
    else:
        tech = None
        if t: reasons.append('no technology recognised')
    ists = bool(ISTS.search(t))
    state = bool(STATE_PHRASE.search(t) or (short and STATE_WORD.search(t) and not ists))
    if ists and state:
        conn = None; reasons.append('both inter-state (ISTS) and state connection are mentioned')
    else:
        conn = 'ISTS' if ists else 'state' if state else None
    offtake = 'C&I' if CNI.search(t) else None
    product = None if tech is None else f'{tech}_{conn.lower()}' if conn else tech
    return {'original': original, 'technology': tech, 'connection': conn, 'offtake': offtake, 'product': product,
            'uncertain': bool(reasons), 'reasons': reasons}


def tags(p: dict) -> set:
    """Legacy technology tags (solar, wind, storage, hybrid, fdre, ists, cni) of a normalised product."""
    tech = p.get('technology') or ''
    out = {'solar_storage': {'solar', 'storage'}, 'wind_storage': {'wind', 'storage'}}.get(tech, {tech} if tech else set())
    if p.get('connection') == 'ISTS': out.add('ists')
    if p.get('offtake') == 'C&I': out.add('cni')
    return out


def compare(tender: dict, auction: dict) -> tuple[bool, list[str], list[str]]:
    """(comparable, reasons it is not, uncertainties). Technology must be equal; connection must be equal when both are known.
    An auction whose connection is not stated is kept, with that uncertainty reported."""
    reasons, unsure = [], []
    if auction.get('technology') is None:
        reasons.append(f'technology of "{auction.get("original") or "(blank)"}" not recognised')
    elif auction['technology'] != tender.get('technology'):
        reasons.append(f'category "{auction.get("original")}" is {LABEL.get(auction["technology"], auction["technology"])}, '
                       f'not {LABEL.get(tender.get("technology"), tender.get("technology") or "the tender technology")}')
    if not reasons and tender.get('connection'):
        if auction.get('connection') and auction['connection'] != tender['connection']:
            reasons.append(f'category "{auction.get("original")}" is {CONN.get(auction["connection"])}, not {CONN.get(tender["connection"])}')
        elif not auction.get('connection'):
            unsure.append('grid connection not stated in the auction category')
    return not reasons, reasons, unsure


LABEL = {'solar': 'solar', 'wind': 'wind', 'solar_storage': 'solar with storage', 'wind_storage': 'wind with storage', 'storage': 'storage',
         'hybrid': 'a wind-solar hybrid', 'fdre': 'firm and dispatchable (FDRE / round-the-clock)'}
CONN = {'ISTS': 'inter-state (ISTS) connected', 'state': 'state (intra-state) connected'}

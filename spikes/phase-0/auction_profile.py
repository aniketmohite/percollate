"""Profile and reconcile the SAMPLE auction history (Tenders + Bids sheets) parsed by xlsx_inspect.py.

Column names are those of the sample file; this is analysis code, not the generic ingestion pipeline.
Usage: python3 -I auction_profile.py"""
import json, re, sys, statistics as st, datetime as dt
from collections import Counter, defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import AUCTION_JSON


def table(d, name):
    s = [x for x in d['sheets'] if x['name'] == name][0]; rows = {}
    for c in s['cells']:
        m = re.match(r'([A-Z]+)(\d+)', c['ref']); rows.setdefault(int(m.group(2)), {})[m.group(1)] = c
    hdr = {k: v['value'] for k, v in rows[1].items()}
    out = []
    for r in sorted(rows)[1:]:
        out.append({'_row': r, **{hdr[k]: (rows[r][k]['value'] if k in rows[r] else None) for k in hdr}})
    return list(hdr.values()), out


def pdate(v):
    if isinstance(v, float):
        return dt.date(1899, 12, 30) + dt.timedelta(days=v), 'serial'
    for f in ('%d.%m.%Y', '%d-%b-%y', '%d-%b-%Y', '%Y-%m-%d', '%d/%m/%Y'):
        try:
            return dt.datetime.strptime(v, f).date(), 'text:' + f
        except (TypeError, ValueError):
            pass
    return None, 'unparsed:' + repr(v)


def paise_scale(t):
    return 100 if (t['Remarks'] or '').lower().startswith('tariffs in paise') else 1


def load():
    d = json.load(open(AUCTION_JSON))
    H, T = table(d, 'Tenders'); HB, B = table(d, 'Bids')
    for t in T:
        t['_rfs'] = pdate(t['RfS date'])[0]; t['_era'] = pdate(t['e-RA date'])[0]
    key = lambda b: tuple(b[c] for c in HB)
    seen, by_tender, dups = set(), defaultdict(list), []
    for b in B:
        if key(b) in seen:
            dups.append(b); continue
        seen.add(key(b)); by_tender[b['Tender ID']].append(b)
    return H, T, HB, B, by_tender, dups


def main():
    H, T, HB, B, bt, dups = load()
    Tm = {t['Tender ID']: t for t in T}
    print(f'TENDERS {len(T)} | BIDS {len(B)} rows, {len(B) - len(dups)} unique; exact duplicates: {[(b["_row"], b["Tender ID"], b["Bidder (as recorded)"]) for b in dups]}')
    fmt = Counter()
    for t in T:
        for col in ('RfS date', 'e-RA date'):
            fmt[(col, pdate(t[col])[1])] += 1
    print('date formats', dict(fmt))
    print('RfS range', min(t['_rfs'] for t in T), max(t['_rfs'] for t in T), '| e-RA range', min(t['_era'] for t in T), max(t['_era'] for t in T))
    for col in H:
        miss = [t['Tender ID'] for t in T if t[col] in (None, '')]
        if miss and col != 'Remarks': print(f'  missing {col}: {len(miss)}')
    print('Agency', dict(Counter(t['Agency'] for t in T))); print('Category', dict(Counter(t['Category'] for t in T)))
    print('Capacity unit', dict(Counter(t['Capacity unit'] for t in T)))
    print('Remarks', [(t['Tender ID'], t['Remarks']) for t in T if t['Remarks']])

    issues = []
    for tid, bs in bt.items():
        t = Tm[tid]; s = paise_scale(t)
        win = [b for b in bs if b['Successful?'] == 'Yes']
        checks = [('n_bidders', len(bs), t['No. of bidders']),
                  ('cap_bid', sum(b['Quoted capacity (MW)'] for b in bs), t['Total capacity bid']),
                  ('cap_awarded', sum(b['Capacity awarded (MW)'] for b in bs), t['Capacity awarded']),
                  ('L1', min(b['Final e-RA tariff (INR/kWh)'] for b in bs), t['L1 tariff (INR/kWh)'])]
        if win: checks.append(('HWT', max(b['Final e-RA tariff (INR/kWh)'] for b in win), t['Highest winning tariff (INR/kWh)']))
        for name, got, exp in checks:
            if abs(got - exp) > 1e-6: issues.append((tid, name, got, exp))
        for b in bs:
            if (b['Capacity awarded (MW)'] > 0) != (b['Successful?'] == 'Yes'): issues.append((tid, 'flag/award mismatch', b['Bidder (as recorded)']))
            if b['Final e-RA tariff (INR/kWh)'] > b['Financial bid tariff (INR/kWh)'] + 1e-9: issues.append((tid, 'eRA>financial', b['Bidder (as recorded)']))
            if t['Ceiling tariff (INR/kWh)'] and b['Financial bid tariff (INR/kWh)'] > t['Ceiling tariff (INR/kWh)'] * s + 1e-9:
                issues.append((tid, 'bid>ceiling', b['Bidder (as recorded)'], b['Financial bid tariff (INR/kWh)'], t['Ceiling tariff (INR/kWh)']))
        rem = t['Capacity offered']
        for b in sorted(bs, key=lambda b: b['Final e-RA tariff (INR/kWh)']):
            exp = min(b['Quoted capacity (MW)'], max(rem, 0)); rem -= exp
            if abs(exp - b['Capacity awarded (MW)']) > 1e-6: issues.append((tid, 'bucket-fill deviation', b['Bidder (as recorded)'])); break
    print(f'\nRECONCILIATION ISSUES (after dedup): {len(issues)}')
    for i in issues: print('  ', i)

    over2 = sum(1 for t in T if t['Highest winning tariff (INR/kWh)'] > t['L1 tariff (INR/kWh)'] * 1.02 + 1e-9)
    over80 = sum(1 for t in T if t['Capacity awarded'] > min(0.8 * t['Total capacity bid'], t['Capacity offered']) + 1e-6)
    print(f'\nHistorical vs current-RfS rules: HWT > L1+2% in {over2}/{len(T)}; award > min(0.8*bid, offered) in {over80}/{len(T)}')

    sol = [t for t in T if t['Category'] == 'Solar (ISTS)']
    hwt = sorted(t['Highest winning tariff (INR/kWh)'] / paise_scale(t) for t in sol)
    print(f'\nSolar (ISTS) n={len(sol)} clearing tariffs {hwt} mean {st.mean(hwt):.3f} sd {st.stdev(hwt):.3f}')
    by = defaultdict(list)
    for t in sol: by[t['_era'].year].append(t['Highest winning tariff (INR/kWh)'] / paise_scale(t))
    print('  by year', {y: round(st.mean(v), 3) for y, v in sorted(by.items())})
    print('  C&I tenders in history:', [t['Tender ID'] for t in T if 'C&I' in f"{t['Tender name']}{t['Category']}"])
    names = Counter(b['Bidder (as recorded)'] for b in B)
    norm = lambda n: re.sub(r'\b(private|pvt|limited|ltd|llp|india|energy|power|the)\b', '', re.sub(r'[^a-z ]', ' ', n.lower())).split()
    groups = defaultdict(set)
    for n in names: groups[' '.join(norm(n)[:1])].add(n)
    var = [sorted(v) for v in groups.values() if len(v) > 1]
    print(f'\nbidder name strings {len(names)}; variant clusters {len(var)} covering {sum(map(len, var))} strings')


if __name__ == '__main__':
    main()

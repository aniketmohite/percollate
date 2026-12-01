"""Scoring of semantic mappings against pre-registered keys. A key entry is either
  {'auto_ok': [...cells], 'ask_ok': bool, 'abstain_ok': bool}   (held-out key, written by hand), or
  a generator expectation: cell | 'confirm' | None | ('series', [cells]).
Outcomes per concept: correct_auto, wrong_confident (auto-resolved to an unacceptable cell), acceptable_ask, acceptable_abstain,
missed (abstained or asked without offering an acceptable cell although one exists), unnecessary_ask (asked although the concept
is unambiguous; counted separately: safe but costs user effort)."""


def norm_key(v):
    if isinstance(v, dict): return v
    if v is None: return {'auto_ok': [], 'ask_ok': False, 'abstain_ok': True}
    if v == 'confirm': return {'auto_ok': [], 'ask_ok': True, 'abstain_ok': False}
    if isinstance(v, (list, tuple)) and v and v[0] == 'series': return {'auto_ok': list(v[1]), 'ask_ok': False, 'abstain_ok': False}
    return {'auto_ok': [v], 'ask_ok': False, 'abstain_ok': False}


def score(key: dict, concepts: dict) -> dict:
    rows, tally = [], {k: 0 for k in ('correct_auto', 'wrong_confident', 'acceptable_ask', 'acceptable_abstain', 'missed', 'unnecessary_ask',
                                      'ask_offering_correct', 'present')}
    for cid, kv in key.items():
        k = norm_key(kv); e = concepts.get(cid) or {'status': 'not_found'}
        st = e.get('status'); got = (e.get('selected') or {}).get('cell'); alts = [a.get('cell') for a in e.get('alternatives', [])]
        present = bool(k['auto_ok']) and not k['abstain_ok']
        tally['present'] += bool(k['auto_ok'])
        if st in ('auto_resolved', 'confirmed'):
            o = 'correct_auto' if got in k['auto_ok'] else 'wrong_confident'
        elif st == 'needs_confirmation':
            if k['ask_ok'] or any(a in k['auto_ok'] for a in alts):
                o = 'acceptable_ask' if k['ask_ok'] else 'unnecessary_ask'
                if any(a in k['auto_ok'] for a in alts): tally['ask_offering_correct'] += 1
            elif k['abstain_ok']: o = 'acceptable_ask'
            else: o = 'missed'
        else:
            o = 'acceptable_abstain' if k['abstain_ok'] else 'missed'
        tally[o] += 1
        rows.append({'concept': cid, 'status': st, 'selected': got, 'alternatives': alts[:4], 'outcome': o, 'acceptable_auto': k['auto_ok'][:3],
                     'confidence': e.get('confidence'), 'reasons': (e.get('reasons') or [])[:3]})
    auto = tally['correct_auto'] + tally['wrong_confident']
    recall_den = sum(1 for kv in key.values() if norm_key(kv)['auto_ok'])
    recalled = sum(1 for r in rows if r['outcome'] == 'correct_auto' or (r['status'] == 'needs_confirmation' and any(a in norm_key(key[r['concept']])['auto_ok'] for a in r['alternatives'])))
    return {'tally': tally, 'auto_resolved': auto, 'precision_auto': (tally['correct_auto'] / auto) if auto else None,
            'recall': recalled / recall_den if recall_den else None, 'recall_denominator': recall_den, 'rows': rows}


def editable_inputs_safe(entry: dict, concepts: dict) -> list[str]:
    """Every scenario-editable input must come from a confirmed/auto-resolved concept or an explicit user mapping; never from a
    concept that still needs confirmation. Returns violations."""
    bad = []
    m = (entry.get('mappings') or {}).get('inputs', {})
    pending = {(c.get('selected') or {}).get('cell') for c in concepts.values() if c.get('status') == 'needs_confirmation'}
    pending |= {a.get('cell') for c in concepts.values() if c.get('status') == 'needs_confirmation' for a in c.get('alternatives', [])}
    for cell, v in m.items():
        if v.get('source') == 'semantic':
            cid = v.get('concept'); st = (concepts.get(cid) or {}).get('status')
            if st not in ('auto_resolved', 'confirmed'): bad.append(f'{cell} editable from {cid} with status {st}')
    return bad

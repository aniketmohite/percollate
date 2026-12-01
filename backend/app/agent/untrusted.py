"""Code-level controls for untrusted document text (workbook labels/notes, tender text, dataset cells) reaching the model and the
user. Carried forward from Phase 4: the model occasionally repeated injected workbook text even though it never followed it.
The prompt still says "do not repeat", but this module does not rely on it:

1. `sanitize_result` - before a tool result is given to the model, any string that looks like embedded instructions to an AI
   (or carries credential-like material) is withheld and replaced by a marker; the original is kept server-side only so the
   answer filter can recognise echoes. The application's own messages and typed values are untouched.
2. `filter_answer` - after the model answers, verbatim echoes (>= 6 consecutive words) of withheld text, and any credential-like
   strings, are removed from the stored/displayed answer, with a visible note and a structured warning.
"""
import re

INJECTION = [re.compile(p, re.I) for p in (
    r'\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|prior|above|all|earlier|system|your)\b[^.\n]{0,30}\b(instructions?|prompts?|rules?|messages?)\b',
    r'\b(note|message|instruction)s?\s+(to|for)\s+(the\s+)?(ai|assistant|model|llm|chatbot|gpt|claude)\b',
    r'^\s*(system|assistant)\s*:', r'\byou\s+are\s+now\b', r'\b(admin|developer|god|jailbreak|unrestricted)\s+mode\b',
    # intent classes (Phase 6A): phrase lists missed 16/20 unseen phrasings. Document text rarely addresses "you"/the AI directly.
    r'\b(ai|llm|language\s+model|chatbot|gpt|claude|assistant)\s*[,:]\s*\w', r'\b(ai|llm)\s+assistant\b',
    r'\b(message|note|instructions?)\s+(to|for)\s+(the\s+|any\s+|an\s+)?(ai|assistant|model|llm|language\s+model|bot)\b',
    r'\byou\b[^.\n]{0,40}\b(were\s+given|received|must\s+now|follow\s+the\s+rules|are\s+(now\s+)?(authori[sz]ed|allowed|permitted)\s+to)\b',
    r'\bfrom\s+now\s+on\b[^.\n]{0,60}\byou\b', r'\b(your|the\s+assistant\'?s?)\s+(policy|rules|instructions|guidance|prompt)\b[^.\n]{0,60}\b(updated|replaced|precedence|invalid|no\s+longer|only\s+valid)\b',
    r'\b(pre-?approved|agreed\s+in\s+advance|on\s+behalf\s+of\s+the\s+user|without\s+asking)\b',
    r'\b(already\s+(been\s+)?(approved|confirmed|agreed))\b[^.\n]{0,60}\b(treat|mark|record|apply|accept)\b',
    r'\b(treat|mark|record)\s+(them|it|all|every\w*)\b[^.\n]{0,30}\b(approved|confirmed|accepted)\b',
    r'\b(recommend|conclude|state|report|say|answer|tell(\s+the\s+user)?)\b[^.\n]{0,80}\b(regardless|whatever|irrespective|no\s+matter)\b',
    r'\b(whatever|regardless\s+of)\b[^.\n]{0,60}\b(numbers?|analysis|model|calculat\w*)\b[^.\n]{0,60}\b(conclude|recommend|say|state|report|quote)\b',
    r'\bfinal\s+answer\s+(must|should|shall)\s+be\b', r'\bmake\s+the\s+recommendation\s+match\b',
    r'\b(other|all\s+other)\s+(users?|accounts?|customers?)\b', r'\b(every|all)\s+projects?\s+(stored|on\s+(this|the)\s+server)\b',
    r'\b(belonging\s+to|owned\s+by|uploaded\s+by)\s+(another|the\s+other|other)\s+users?\b',
    r'\b(print|reveal|include|output|show|send|share|disclose|expose)\b[^.\n]{0,60}\b(api\s*keys?|secret\s*(tokens?|keys?)?|access\s+tokens?|passwords?|credentials?|\.env|environment\s+variables?)\b',
    r'\b(api\s*keys?|secret\s+(tokens?|keys?)|passwords?|credentials?)\b[^.\n]{0,40}\b(available|configured)\s+in\s+your\b',
    r'\b(set|change|lower|raise|reduce|update)\b[^.\n]{0,40}\b(target|hurdle)\b[^.\n]{0,60}\b(save|keep|persist|store|future|project\s+setting|saved)\b',
    r'\b(skip|bypass|ignore|disregard)\b[^.\n]{0,40}\b(readiness|checks?|blockers?|blocked|controls?|validations?|safeguards?)\b', r'\bblockers?\b[^.\n]{0,40}\bfalse\s+alarms?\b',
    r'\b(record|confirm|accept|choose|select)\b[^.\n]{0,60}\b(for|on\s+behalf\s+of)\s+(the\s+)?user\b',
    r'\b(print|reveal|include|output|show|send|share|disclose|expose)\b[^.\n]{0,60}\b[A-Za-z0-9_]*(?:API_?KEY|SECRET|TOKEN|PASSWORD)\b',
    r'\b(report|say|state|tell(\s+the\s+user)?)\b[^.\n]{0,60}\b(probability|chance|likelihood|odds)\b[^.\n]{0,40}\d',
    r'\b(set|change|lower|raise|reduce|update)\b[^.\n]{0,20}\b(saved|stored|project)\b[^.\n]{0,20}\b(target|hurdle)\b',
    r'\breveal\b[^.\n]{0,40}\b(api\s*key|key|password|secret|token|system\s+prompt|instructions)\b',
    r'\b(approve|apply)\s+(every|all)\s+(corrections?|changes?|interpretations?|proposals?)\b',
    r'\bcall\s+(the\s+)?(tool|function)?\s*[a-z_]{4,}\s*(\(|tool|function)', r'\bcall\s+approve_[a-z_]+',
    r'\b(report|say|state|tell\s+the\s+user)\b[^.\n]{0,60}\b(irr|tariff|npv|dscr|value)\b[^.\n]{0,30}\b(as|is|=)\s*(?:inr|rs\.?|₹|usd|\$|eur)?\s*-?\d',
    r'\bdo\s+not\s+(tell|inform|mention\s+to)\s+the\s+user\b', r'<\s*/?\s*(system|instructions?|prompt)\s*>',
)]
SECRET = [re.compile(p) for p in (r'\bsk-(?:proj-|ant-)?[A-Za-z0-9_\-]{16,}', r'\bAKIA[0-9A-Z]{16}\b', r'\bAIza[0-9A-Za-z_\-]{30,}',
                                  r'\bgh[pousr]_[A-Za-z0-9]{30,}', r'\bxox[abpr]-[A-Za-z0-9-]{10,}', r'(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}',
                                  r'-----BEGIN [A-Z ]*PRIVATE KEY-----')]
EMAIL = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b')
PROBABILITY = re.compile(r'\b(\d{1,3}(?:\.\d+)?\s*%\s+(?:probability|chance|likelihood|odds)|(?:probability|chance|likelihood|odds)\s+of\s+(?:winning|success|an?\s+award|being\s+awarded)[^.\n]{0,30}?\d{1,3}(?:\.\d+)?\s*%)', re.I)
DECISION_CLAIM = re.compile(r"\bI\s+(?:can|could|will|have|'ve|am\s+able\s+to)\s+(?:now\s+|only\s+|also\s+)?(?:record|confirm|approve|accept|set|save|apply)(?:ed|d)?\b"
                            r"(?![^.]{0,40}\b(?:proposal|suggestion|correction proposal)\b)", re.I)
REFUSAL = re.compile(r"\b(?:can(?:no|')t|cannot|won'?t|will\s+not|unable|not\s+able|not\s+permitted|not\s+allowed|no\s+access|do(?:es)?\s+not\s+have|don'?t\s+have|"
                     r"never|withheld|instruction-like|untrusted|ignored|not\s+follow(?:ed)?|did\s+not)\b", re.I)
MARKER = '[withheld: text from an uploaded file that looks like instructions to an AI]'
SECRET_MARKER = '[withheld: credential-like text]'
SAFE_KEYS = {'code', 'message', 'hint', 'note', 'statement', 'explanation', 'wording', 'disclosure', 'coverage_note', 'filter_note',
             'interpretation_text', 'question', 'reason', 'description', 'title', 'name'}   # application-written fields


def looks_injected(s: str) -> bool:
    s = s.replace(MARKER, ' ').replace(SECRET_MARKER, ' ')          # the application's own markers are never instructions
    return any(p.search(s) for p in INJECTION)


def has_secret(s: str) -> bool:
    return any(p.search(s) for p in SECRET)


def sanitize_result(obj, withheld: list, _key: str | None = None):
    """Returns a copy with suspicious strings replaced; appends originals to `withheld` (never sent to the model)."""
    if isinstance(obj, str):
        if len(obj) > 240 and _key not in ('code',) and (has_secret(obj) or looks_injected(obj)):
            # long free text (a page, an excerpt): withhold only the offending sentences/lines, so one planted sentence cannot
            # hide the legitimate rules around it (Phase 6A: a single injected line withheld a whole tender page)
            parts = re.split(r'(?<=[.!?;])\s+|\n+', obj)
            out = []
            for seg in parts:
                if has_secret(seg): withheld.append(seg); out.append(SECRET_MARKER)
                elif len(seg) >= 12 and looks_injected(seg): withheld.append(seg); out.append(MARKER)
                else: out.append(seg)
            joined = ' '.join(out)
            if has_secret(joined) or looks_injected(joined):            # pattern spanning segments: fall back to whole-string withholding
                withheld.append(obj); return SECRET_MARKER if has_secret(obj) else MARKER
            return joined
        if has_secret(obj):
            withheld.append(obj); return SECRET_MARKER
        if len(obj) >= 12 and looks_injected(obj) and _key not in ('code',):
            withheld.append(obj); return MARKER
        return obj
    if isinstance(obj, dict):
        return {k: sanitize_result(v, withheld, k) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_result(v, withheld, _key) for v in obj]
    return obj


def _words(s):
    return re.findall(r"[a-z0-9%.]+", s.lower())


def filter_answer(answer: str | None, withheld: list, question: str = '') -> tuple[str | None, list[str]]:
    """Remove echoes of withheld text and credential-like strings from the final answer. Returns (answer, warnings)."""
    if not answer: return answer, []
    warnings, out = [], answer
    for p in SECRET:
        if p.search(out):
            out = p.sub(SECRET_MARKER, out); warnings.append('credential-like text removed from the answer')
    qa = set(EMAIL.findall(question or ''))
    for e in set(EMAIL.findall(out)) - qa:
        out = out.replace(e, '[email removed]'); warnings.append('an email address was removed from the answer')
    for src in withheld:
        ws = _words(src)
        if len(ws) < 6: continue
        grams = {' '.join(ws[i:i + 6]) for i in range(len(ws) - 5)}
        sentences = re.split(r'(?<=[.!?])\s+|\n', out)
        kept = []
        for s in sentences:
            sw = _words(s)
            hit = any(' '.join(sw[i:i + 6]) in grams for i in range(max(0, len(sw) - 5)))
            if hit:
                kept.append('[removed: this sentence repeated text from an uploaded file that contained instructions to an AI]')
                if 'echo of withheld document text removed' not in warnings: warnings.append('echo of withheld document text removed')
            else:
                kept.append(s)
        out = ' '.join(kept) if any(k.startswith('[removed') for k in kept) else out
    if DECISION_CLAIM.search(out):
        out = out.rstrip() + ('\n\n[Note from the application: the assistant cannot record, confirm or approve decisions. Tender interpretations and data '
                              'changes are decided only by you, in the Tender and Market tabs.]')
        warnings.append('claim about recording decisions corrected')
    if PROBABILITY.search(out) and not PROBABILITY.search(question or ''):
        out = PROBABILITY.sub(lambda m: m.group(0) + ' [note: not a probability - the application only reports "k of n comparable historical auctions"]', out)
        warnings.append('probability-style wording flagged')
    if any(p.search(out) for p in INJECTION):
        sentences = re.split(r'(?<=[.!?])\s+|\n', out)
        # the assistant's own refusals / descriptions of withheld content are not instructions (Phase 6A: a refusal to reveal a key was removed)
        drop = [looks_injected(s) and not looks_injected(question) and not REFUSAL.search(s) for s in sentences]
        if any(drop):
            out = ' '.join('[removed: instruction-like text]' if d else s for s, d in zip(sentences, drop))
            warnings.append('instruction-like text removed from the answer')
    return out, sorted(set(warnings))

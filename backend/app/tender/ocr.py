"""Optional local OCR (Tesseract) for pages without reliable native text. Applied selectively, page by page.

Steps per page: render at 300 dpi → orientation detection (Tesseract OSD; 90/180/270° corrections) → deskew (projection-profile
search, Pillow only) → recognition with word confidences (TSV) → lines carrying `ocr: True`, mean and minimum confidence.
Suspicious tokens (digits mixed with O/o/I/l/|, doubled decimal points, % or ₹ adjacent to letters) are reported so that the
extractor never accepts an uncertain OCR value for a material requirement without your confirmation.
"""
import re, shutil, subprocess
from pathlib import Path

SUSPECT = re.compile(r'(?<![A-Za-z])(?=[\dOoIl|,.]*\d)(?=[\dOoIl|,.]*[OoIl|])[\dOoIl|][\dOoIl|,.]{1,}(?![A-Za-z])|\d\.\.\d|\d,\.\d|\d\.,\d')


def status() -> dict:
    from app.core.config import get_settings
    s = get_settings()
    path = shutil.which('tesseract')
    out = {'enabled': bool(s.ocr_enabled), 'binary_available': bool(path), 'available': bool(s.ocr_enabled and path), 'version': None, 'languages': []}
    if path:
        try:
            v = subprocess.run([path, '--version'], capture_output=True, text=True, timeout=10)
            out['version'] = (v.stdout or v.stderr).splitlines()[0].replace('tesseract', '').strip()
            langs = subprocess.run([path, '--list-langs'], capture_output=True, text=True, timeout=10)
            out['languages'] = [l.strip() for l in langs.stdout.splitlines()[1:] if l.strip()]
        except (OSError, subprocess.TimeoutExpired, IndexError):
            pass
    if not out['available']:
        out['detail'] = ('OCR disabled by configuration (PERCOLLATE_OCR_ENABLED=false).' if path else
                         'Tesseract is not installed: scanned pages are listed as unreadable and block affected decisions.')
    return out


def _run(args, timeout):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def _orientation(png: Path, timeout: float) -> tuple[int, float]:
    try:
        r = _run(['tesseract', str(png), '-', '--psm', '0'], timeout)
    except (OSError, subprocess.TimeoutExpired):
        return 0, 0.0
    rot = re.search(r'Rotate:\s*(\d+)', r.stdout or ''); conf = re.search(r'Orientation confidence:\s*([\d.]+)', r.stdout or '')
    return (int(rot.group(1)) if rot else 0), (float(conf.group(1)) if conf else 0.0)


def _profile_score(img) -> float:
    """Sharpness of the horizontal projection: text rows aligned with the pixel grid give strong row-to-row contrast."""
    col = img.resize((1, img.height), resample=4)                    # BOX filter: mean darkness per row
    vals = list(col.getdata())
    return sum((a - b) ** 2 for a, b in zip(vals, vals[1:]))


def _skew_angle(img) -> float:
    from PIL import ImageOps
    g = ImageOps.invert(img.convert('L'))
    small = g.resize((max(200, g.width // 3), max(200, g.height // 3)))
    best = (0.0, _profile_score(small))
    for a in [x / 2 for x in range(-12, 13) if x]:
        sc = _profile_score(small.rotate(a, resample=2, fillcolor=0))
        if sc > best[1]: best = (a, sc)
    centre = best[0]
    for a in [centre + d / 10 for d in range(-5, 6) if d]:
        sc = _profile_score(small.rotate(a, resample=2, fillcolor=0))
        if sc > best[1]: best = (a, sc)
    return round(best[0], 2)


def capped_dpi(width_pt: float, height_pt: float, dpi: int, max_pixels: int) -> int:
    """Highest resolution <= dpi at which the page bitmap stays within max_pixels (bounds render memory before allocating it)."""
    px = (width_pt / 72 * dpi) * (height_pt / 72 * dpi)
    if px <= max_pixels: return dpi
    return max(1, int(dpi * (max_pixels / px) ** 0.5))


MIN_OCR_DPI = 100


def ocr_page(page, workdir: Path, timeout: float = 90.0, dpi: int = 300) -> dict | None:
    st = status()
    if not st['available']: return None
    from app.core.config import get_settings
    dpi = capped_dpi(float(page.width), float(page.height), dpi, get_settings().ocr_max_pixels)
    if dpi < MIN_OCR_DPI: return None                  # page too large to render legibly within the memory bound: stays unreadable
    png = workdir / f'ocr-{page.page_number}.png'
    try:
        img = page.to_image(resolution=dpi).original.convert('RGB')
        img.save(png)
        rot, rconf = _orientation(png, timeout)
        if rot in (90, 180, 270) and rconf >= 1.0:
            img = img.rotate(-rot, expand=True, fillcolor='white'); img.save(png)
        skew = _skew_angle(img)
        if abs(skew) >= 0.3:
            img = img.rotate(skew, resample=3, expand=True, fillcolor='white'); img.save(png)
        r = _run(['tesseract', str(png), '-', '--psm', '3', 'tsv'], timeout)
        if r.returncode != 0: return None
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        png.unlink(missing_ok=True)
    from app.tender import layout
    words = []
    for row in (r.stdout or '').splitlines()[1:]:
        f = row.split('\t')
        if len(f) < 12 or not f[11].strip(): continue
        try: conf = float(f[10])
        except ValueError: continue
        if conf < 0: continue
        left, top, w_, h_ = (int(f[6]) * 72 / dpi, int(f[7]) * 72 / dpi, int(f[8]) * 72 / dpi, int(f[9]) * 72 / dpi)
        words.append({'text': f[11].strip(), 'x0': left, 'x1': left + w_, 'top': top, 'bottom': top + h_, 'size': h_, 'conf': conf})
    # the same reading-order engine as native text: table rows stay together, scanned columns are read column by column
    lines, lay = layout.analyse(words, img.width * 72 / dpi, img.height * 72 / dpi)
    low = [w['text'] for w in words if w['conf'] < 70]
    for l in lines:
        l['ocr'] = True
        fixed = normalise_ocr_text(l['text'])
        if fixed != l['text']: l['ocr_original'] = l['text']; l['text'] = fixed
        susp = [m.group(0) for m in SUSPECT.finditer(l['text'])]
        if susp: l['suspect'] = susp
    if not lines: return None
    allc = [l['conf'] for l in lines]
    return {'lines': lines, 'layout': {k: lay[k] for k in ('columns', 'uncertain', 'reason')}, 'rotation': rot if rconf >= 1.0 else 0, 'skew_deg': skew,
            'mean_conf': round(sum(allc) / len(allc), 1),
            'low_confidence_words': low[:50], 'dpi': dpi, 'engine': f"tesseract {st['version'] or ''}".strip()}


def native_text_unreliable(lines: list[dict]) -> bool:
    """Garbled native text (unmapped glyphs, mostly non-words): such pages are re-read with OCR."""
    txt = ' '.join(l['text'] for l in lines)
    if len(txt) < 200: return False
    if txt.count('(cid:') >= 5: return True
    toks = txt.split()
    wordy = sum(1 for t in toks if re.fullmatch(r"[A-Za-z][A-Za-z'\-]{1,}[.,;:]?", t))
    return wordy / max(1, len(toks)) < 0.25


def normalise_ocr_text(t: str) -> str:
    """Conservative, reversible clean-up of typical OCR artefacts (the original line is kept): spaces inside digit groups
    ("15,00, 000" -> "15,00,000") and misread capacity units ("MVW", "MWW", "MVV" -> "MW")."""
    t = re.sub(r'(?<=\d,)\s+(?=\d{2,3}\b)', '', t)
    t = re.sub(r'(?<=\d)\s+(?=,\d{2,3}\b)', '', t)
    t = re.sub(r'(?<![A-Za-z])M(?:VW|WW|VV|W\.?V)(?![A-Za-z])', 'MW', t)
    return t

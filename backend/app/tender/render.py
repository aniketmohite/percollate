"""Page preview rendering, isolated from the API process.

Rendering a PDF page decodes its content in native code (pdfium), outside Python's control: in Phase 6B one crafted page took the
API server to 2.8 GB. Previews are therefore rendered by a short-lived child process with a pixel cap (resolution reduced before
the bitmap is allocated), a memory watchdog, a time limit and at most two renders at a time. A failure returns a clear error and
the API process is unaffected.

Child usage (internal): python -m app.tender.render <pdf> <page> <dpi> <max_pixels>  -> PNG bytes on stdout
"""
import io, subprocess, sys, threading, time
from pathlib import Path

_slots = threading.BoundedSemaphore(2)
BACKEND = Path(__file__).resolve().parents[2]


class RenderFailed(RuntimeError):
    pass


def render_page(pdf: Path, page: int, dpi: int = 110) -> bytes:
    from app.core.config import get_settings
    from app.workers.procmem import tree_rss_kb
    s = get_settings()
    if not _slots.acquire(timeout=s.page_image_timeout_seconds):
        raise RenderFailed('Page previews are busy; try again in a moment.')
    try:
        p = subprocess.Popen([sys.executable, '-m', 'app.tender.render', str(pdf), str(page), str(dpi), str(s.page_image_max_pixels)],
                             cwd=BACKEND, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        out, err, box = [], [], {}
        t_out = threading.Thread(target=lambda: out.append(p.stdout.read()), daemon=True); t_out.start()
        t_err = threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True); t_err.start()
        end = time.monotonic() + s.page_image_timeout_seconds; limit_kb = s.page_image_max_memory_mb * 1024
        while p.poll() is None:
            if time.monotonic() > end: box['why'] = 'timed out'; break
            kb = tree_rss_kb(p.pid) or 0
            if kb > limit_kb: box['why'] = f'needed more than {s.page_image_max_memory_mb} MB'; break
            time.sleep(0.1)
        if box:
            p.kill(); p.wait(5)
            raise RenderFailed(f'This page could not be rendered as a preview ({box["why"]}). The analysis is unaffected.')
        t_out.join(5); t_err.join(5)
        if p.returncode == 3: return b''                                   # no such page
        if p.returncode != 0:
            raise RenderFailed('This page could not be rendered as a preview. The analysis is unaffected.')
        return out[0]
    finally:
        _slots.release()


def _child(pdf: str, page: int, dpi: int, max_pixels: int) -> None:
    import pdfplumber
    from app.tender import pdfguard
    from app.tender.ocr import capped_dpi
    with pdfguard.bounded():
        with pdfplumber.open(pdf) as doc:
            if not 1 <= page <= len(doc.pages): sys.exit(3)
            pg = doc.pages[page - 1]
            d = capped_dpi(float(pg.width), float(pg.height), dpi, max_pixels)
            buf = io.BytesIO(); pg.to_image(resolution=max(d, 1)).original.convert('RGB').save(buf, 'PNG')
    sys.stdout.buffer.write(buf.getvalue())


if __name__ == '__main__':
    _child(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))

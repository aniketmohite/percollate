"""Bounded decompression for PDF parsing (decompression-bomb guard).

pdfminer inflates every FlateDecode stream it reads with an unbounded `zlib.decompress`. A 2 MB upload whose content stream
inflates to gigabytes therefore exhausted memory (Phase 6B: 2 GB stream -> 2.8 GB resident; a 25 MB upload could reach ~25 GB).
While `bounded()` is active, pdfminer's zlib calls go through a shim that stops at a per-stream and a per-document limit and
raises `StreamTooLarge`, which the tender analysis reports as LIMIT_EXCEEDED. Images are not inflated by text extraction, so
the limits apply to content, font and object streams; legitimate tenders use a small fraction of them.
"""
import contextlib, threading, zlib

PER_STREAM_MB = 256
PER_DOCUMENT_MB = 1024
_local = threading.local()


class StreamTooLarge(ValueError):
    pass


def _trip(msg: str):
    """Record the first violation. pdfminer/pdfplumber catch some exceptions internally, so the guard remembers the trip,
    refuses every later decompression and re-raises when it closes: a tripped document can never parse 'successfully'."""
    st = getattr(_local, 'state', None)
    if st is not None and not st.get('tripped'): st['tripped'] = msg
    return StreamTooLarge(st['tripped'] if st is not None else msg)


def _account(n: int) -> None:
    st = getattr(_local, 'state', None)
    if st is None: return
    if st.get('tripped'): raise _trip(st['tripped'])
    st['total'] += n
    if st['total'] > st['doc_limit']:
        raise _trip(f'its compressed streams expand to more than {st["doc_limit"] // (1 << 20)} MB in total '
                    '(a decompression bomb or an unusually built file)')


class _BoundedDecompressObj:
    def __init__(self, limit):
        self._d, self._limit, self._n = zlib.decompressobj(), limit, 0

    def decompress(self, data, max_length=0):
        _account(0)
        out = self._d.decompress(data, self._limit - self._n + 1)
        self._n += len(out)
        if self._n > self._limit:
            raise _trip(f'one compressed stream expands to more than {self._limit // (1 << 20)} MB')
        _account(len(out))
        return out

    def flush(self, *a):
        out = self._d.flush(); self._n += len(out); _account(len(out))
        return out

    def __getattr__(self, k):
        return getattr(self._d, k)


class _BoundedZlib:
    """Stands in for the `zlib` module inside pdfminer.pdftypes while active."""
    error = zlib.error

    def __init__(self, per_stream):
        self.per_stream = per_stream

    def decompress(self, data, *a, **k):
        d = _BoundedDecompressObj(self.per_stream)
        out = d.decompress(data)
        if d._d.unconsumed_tail:
            raise _trip(f'one compressed stream expands to more than {self.per_stream // (1 << 20)} MB')
        if not d._d.eof:
            raise zlib.error('incomplete or truncated stream')      # same signal pdfminer already handles for damaged data
        return out

    def decompressobj(self, *a, **k):
        return _BoundedDecompressObj(self.per_stream)

    def __getattr__(self, k):
        return getattr(zlib, k)


@contextlib.contextmanager
def bounded(per_stream_mb: int | None = None, per_document_mb: int | None = None):
    """Re-entrant: inside an active guard the outer limits stay in force."""
    if getattr(_local, 'state', None) is not None:
        yield; return
    if per_stream_mb is None or per_document_mb is None:
        from app.core.config import get_settings
        s = get_settings()
        per_stream_mb = per_stream_mb or s.pdf_max_stream_mb; per_document_mb = per_document_mb or s.pdf_max_inflated_mb
    import pdfminer.pdftypes as pt
    prev = pt.zlib
    pt.zlib = _BoundedZlib(per_stream_mb << 20)
    _local.state = {'total': 0, 'doc_limit': per_document_mb << 20}
    try:
        yield
        if _local.state.get('tripped'): raise StreamTooLarge(_local.state['tripped'])
    finally:
        pt.zlib = prev; _local.state = None

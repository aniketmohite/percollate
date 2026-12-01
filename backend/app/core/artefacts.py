"""Bounded loading of large analysis artefacts (workbook structure/graph, market datasets) inside the API process.

Phase 6B found the API process caching parsed artefacts by COUNT (8-16 entries each): a 200k-row market dataset is 166 MB of
JSON (~0.9 GB parsed) and a 1M-cell workbook structure 31 MB (several hundred MB with its graph), so a few users with large
inputs could exhaust the server's memory although no single upload or run was too big. Here:
  * the cache is bounded by the ESTIMATED MEMORY of the cached values (PERCOLLATE_API_CACHE_MB, least-recently-used
    eviction). Weights are file size x a factor measured in Phase 6B (a 31.7 MB structure.json parses to ~438 MB, its graph
    adds ~168 MB; a 40.6 MB market dataset parses to ~232 MB); an artefact larger than the budget is parsed for the request
    and not kept;
  * at most PERCOLLATE_API_HEAVY_LOADS artefacts are parsed at the same time (others wait), so concurrent requests cannot
    multiply the transient parse memory.
"""
import os, threading
from collections import OrderedDict

_lock = threading.Lock()
_tls = threading.local()
_entries: OrderedDict = OrderedDict()             # key -> (weight_bytes, value)
_total = [0]
_slots: threading.BoundedSemaphore | None = None


def _settings():
    from app.core.config import get_settings
    return get_settings()


def _sem() -> threading.BoundedSemaphore:
    global _slots
    with _lock:
        if _slots is None: _slots = threading.BoundedSemaphore(max(1, _settings().api_heavy_loads))
        return _slots


def get(key, weight_bytes: int, loader):
    """Value for `key` (include the file mtime in the key), loading it with `loader()` under the concurrency bound."""
    with _lock:
        if key in _entries:
            _entries.move_to_end(key); return _entries[key][1]
    held = getattr(_tls, 'held', 0)
    sem = _sem() if not held else None                         # re-entrant: a loader that loads another artefact (graph ->
    if sem: sem.acquire()                                      # structure) keeps its slot; otherwise 2 such loads would deadlock
    _tls.held = held + 1
    try:
        with _lock:                                            # another request may have loaded it while we waited
            if key in _entries:
                _entries.move_to_end(key); return _entries[key][1]
        value = loader()
    finally:
        _tls.held = held
        if sem: sem.release()
    budget = _settings().api_cache_mb << 20
    if weight_bytes <= budget:
        with _lock:
            if key not in _entries:
                _entries[key] = (weight_bytes, value); _total[0] += weight_bytes
            while _total[0] > budget and _entries:
                _, (w, _v) = _entries.popitem(last=False); _total[0] -= w
    return value


PARSE_FACTOR = {'structure': 14, 'graph': 6, 'json': 6}       # in-memory bytes per file byte (measured)


def file_weight(*paths, kind: str = 'json') -> int:
    return PARSE_FACTOR[kind] * sum(os.path.getsize(p) for p in paths if os.path.exists(p))


def clear() -> None:
    global _slots
    with _lock:
        _entries.clear(); _total[0] = 0; _slots = None


def stats() -> dict:
    with _lock:
        return {'entries': len(_entries), 'cached_estimated_mb': round(_total[0] / (1 << 20), 1)}

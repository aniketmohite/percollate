"""Memory used by a process tree (the run's child process plus everything it started: LibreOffice, OCR, renderers).

What is measured is each process's FOOTPRINT, not its resident set: under memory pressure the operating system compresses or swaps
pages out, so the resident size understates real use exactly when it matters (Phase 6B: two runs holding 2.5 GB each reported
474-599 MB resident on a host that was swapping, and were not stopped).
  * macOS: `ri_phys_footprint` from proc_pid_rusage (libproc) - includes compressed and swapped memory;
  * Linux: VmRSS + VmSwap from /proc/<pid>/status;
  * otherwise: resident size from `ps`.
No extra dependencies. A sampling failure returns None and never stops a run."""
import ctypes, ctypes.util, os, subprocess, sys
from pathlib import Path

_libproc = None
if sys.platform == 'darwin':
    try:
        _libproc = ctypes.CDLL(ctypes.util.find_library('proc') or '/usr/lib/libproc.dylib', use_errno=True)
    except OSError:
        _libproc = None
RUSAGE_INFO_V2, _FOOTPRINT_OFFSET = 2, 72          # rusage_info_v2: uuid[16], 6 x uint64, resident_size, phys_footprint


def _footprint_darwin_kb(pid: int) -> int | None:
    buf = ctypes.create_string_buffer(512)
    if _libproc.proc_pid_rusage(ctypes.c_int(pid), ctypes.c_int(RUSAGE_INFO_V2), buf) != 0: return None
    return int.from_bytes(buf.raw[_FOOTPRINT_OFFSET:_FOOTPRINT_OFFSET + 8], 'little') // 1024


def _footprint_linux_kb(pid: int) -> int | None:
    try:
        kb = 0
        for line in Path(f'/proc/{pid}/status').read_text().splitlines():
            if line.startswith(('VmRSS:', 'VmSwap:')): kb += int(line.split()[1])
        return kb
    except (OSError, ValueError, IndexError):
        return None


def _table() -> dict[int, tuple[int, int]]:
    """pid -> (ppid, resident kB)."""
    if Path('/proc/self/stat').exists():
        out, page = {}, os.sysconf('SC_PAGE_SIZE') // 1024
        for d in Path('/proc').iterdir():
            if not d.name.isdigit(): continue
            try:
                ppid = int((d / 'stat').read_text().rsplit(')', 1)[1].split()[1])
                out[int(d.name)] = (ppid, int((d / 'statm').read_text().split()[1]) * page)
            except (OSError, ValueError, IndexError):
                continue
        return out
    r = subprocess.run(['ps', '-A', '-o', 'pid=,ppid=,rss='], capture_output=True, text=True, timeout=5)
    out = {}
    for line in r.stdout.splitlines():
        p = line.split()
        if len(p) == 3 and all(x.isdigit() for x in p): out[int(p[0])] = (int(p[1]), int(p[2]))
    return out


def footprint_kb(pid: int, resident_kb: int = 0) -> int:
    v = None
    if _libproc is not None: v = _footprint_darwin_kb(pid)
    elif Path('/proc/self/status').exists(): v = _footprint_linux_kb(pid)
    return max(v or 0, resident_kb)


def tree_rss_kb(pid: int) -> int | None:
    """Memory footprint of `pid` and all its descendants, in kB (name kept for compatibility)."""
    try:
        t = _table()
    except (OSError, subprocess.SubprocessError):
        return None
    if pid not in t: return None
    members, frontier = [pid], {pid}
    while frontier:
        kids = {k for k, (pp, _) in t.items() if pp in frontier}
        members += kids; frontier = kids
    return sum(footprint_kb(p, t[p][1]) for p in members)

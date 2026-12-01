"""Upload validation and immutable source storage.

Two separate outcomes:
  * acceptance  - the file is a readable, supported, within-limits document -> stored as a new immutable source version
  * calculation eligibility - accepted workbooks with macros or external references are stored (structural review is still
    possible) but flagged calculation_eligible=False with blocking issues. Nothing is ever executed or fetched.
Rejected files are never stored (temp file removed). This is input validation, not an OS-level sandbox.
"""
import csv, hashlib, io, os, re, threading, uuid, zipfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import UploadFile

from app.contracts.models import (CapabilityLevel, ErrorCode, IssueClass, RunStatus, Severity, SourceDocument, SourceKind,
                                  SourceReference, ValidationIssue)
from app.core.config import get_settings
from app.core.errors import AppError
from app.storage.paths import display_filename, ensure_within, sources_dir

CATEGORIES = {
    'financial_workbook': (SourceKind.workbook, {'xlsx', 'xlsm'}),
    'tender_document': (SourceKind.tender_pdf, {'pdf'}),
    'tender_amendment': (SourceKind.tender_pdf, {'pdf'}),       # corrigenda/addenda: additive, several may be active
    'auction_data': (SourceKind.auction_data, {'xlsx', 'xlsm', 'csv'}),
}
EXT_FOR = {'xlsx': {'.xlsx'}, 'xlsm': {'.xlsm'}, 'pdf': {'.pdf'}, 'csv': {'.csv'}}
ADDITIVE_CATEGORIES = {'tender_amendment'}             # a new upload does not supersede earlier ones
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def project_lock(project_id: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(project_id, threading.Lock())


def _issue(sev, cat, code, cls, desc, src_id, blocks=(), evidence=None):
    return ValidationIssue(id=uuid.uuid4(), severity=sev, category=cat, code=code, issue_class=cls, description=desc,
                           references=[SourceReference(source_id=src_id, ref_type='derived', extractor='upload-validator@1')],
                           evidence=evidence or {}, blocks=list(blocks))


def _reject(code: ErrorCode, msg: str, status: int = 422, **details):
    raise AppError(code, msg, status, details)


def sniff(head: bytes) -> str:
    if head.startswith(b'PK\x03\x04'): return 'zip'
    if head.startswith(b'%PDF-'): return 'pdf'
    if head.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'): return 'ole'
    try:
        head.decode('utf-8')
        return 'text'
    except UnicodeDecodeError:
        # may have cut a multi-byte char at the boundary
        try: head[:-3].decode('utf-8'); return 'text'
        except UnicodeDecodeError: return 'unknown'


PROLOG_SCAN_LIMIT = 1 << 20


def _declares_dtd(z: zipfile.ZipFile, info: zipfile.ZipInfo) -> bool:
    """True if the XML part declares a document type or entities before its root element (OOXML never does: it is how
    entity-expansion and external-entity attacks are carried). Unusually long prologs are treated as suspicious."""
    buf, pos = b'', 0
    with z.open(info) as f:
        while True:
            chunk = f.read(65536)
            buf += chunk
            while True:
                i = buf.find(b'<', pos)
                if i < 0 or i + 4 > len(buf): break
                nxt = buf[i + 1:i + 4]
                if nxt[:1] == b'?':
                    j = buf.find(b'?>', i)
                    if j < 0: break
                    pos = j + 2
                elif nxt == b'!--':
                    j = buf.find(b'-->', i)
                    if j < 0: break
                    pos = j + 3
                elif nxt[:1] == b'!':
                    return True                                          # <!DOCTYPE / <!ENTITY
                else:
                    return False                                         # root element reached
            if not chunk: return False
            if len(buf) > PROLOG_SCAN_LIMIT: return True


_EXT_FORMULA = re.compile(rb'<(?:\w+:)?f\b[^>]*>([^<]*)</(?:\w+:)?f>')
_EXT_REF = re.compile(rb"\[[^\]]+\][^!]*!")
SCAN_CHUNK = 1 << 20


def _external_formulas(z: zipfile.ZipFile, name: str, limit: int) -> list[str]:
    """Formulas that refer to another workbook ("[1]Sheet!A1"), found by STREAMING the worksheet part in 1 MB chunks: the API
    process never holds a whole worksheet in memory (Phase 6B: a 25 MB upload expands to ~200 MB of sheet XML). Chunks are cut
    before the last cell start, so a formula is never split between chunks."""
    found, tail = [], b''
    with z.open(name) as f:
        while True:
            chunk = f.read(SCAN_CHUNK)
            buf = tail + chunk
            if chunk:
                cut = max(buf.rfind(b'<c '), buf.rfind(b'<c>'))
                if cut <= 0: cut = buf.rfind(b'<') if len(buf) > 8 * SCAN_CHUNK else 0   # one giant cell: bounded fallback
                part, tail = (buf[:cut], buf[cut:]) if cut > 0 else (b'', buf)
            else:
                part, tail = buf, b''
            for m in _EXT_FORMULA.finditer(part):
                if _EXT_REF.search(m.group(1)):
                    found.append(f'{name}: {m.group(1)[:80].decode("utf-8", "replace")}')
                    if len(found) >= limit: return found
            if not chunk: return found


def inspect_xlsx(path: Path, src_id: uuid.UUID) -> tuple[str, list[ValidationIssue]]:
    s = get_settings(); issues = []
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        _reject(ErrorCode.FILE_CORRUPT, 'This file is not a readable Excel workbook (damaged archive).')
    with z:
        infos = z.infolist()
        if len(infos) > s.max_zip_entries:
            _reject(ErrorCode.ZIP_BOMB_SUSPECTED, f'The workbook package has too many parts ({len(infos)}).', entries=len(infos))
        total = sum(i.file_size for i in infos)
        if total > s.max_zip_uncompressed_mb * 1024 * 1024:
            _reject(ErrorCode.ZIP_BOMB_SUSPECTED, 'The workbook expands beyond the allowed size.', uncompressed_bytes=total)
        for i in infos:
            n = i.filename
            if n.startswith('/') or '..' in n.split('/') or '\\' in n or ':' in n:
                _reject(ErrorCode.FILE_CORRUPT, 'The workbook package contains unsafe part names.')
            if i.compress_size and i.file_size / i.compress_size > s.max_zip_ratio and i.file_size > 1024 * 1024:
                _reject(ErrorCode.ZIP_BOMB_SUSPECTED, 'The workbook package has a suspicious compression ratio.', part=n)
        names = {i.filename for i in infos}
        if len({n.lower() for n in names}) != len(infos):
            # Package part names must be unique (case-insensitively, OPC). Duplicates let the analysis and the calculation engine
            # read DIFFERENT copies of the same part.
            _reject(ErrorCode.FILE_CORRUPT, 'The workbook package contains duplicate parts. Re-save the file in Excel and upload it again.')
        if '[Content_Types].xml' not in names or 'xl/workbook.xml' not in names:
            _reject(ErrorCode.FILE_CORRUPT, 'This archive is not an Excel workbook.')
        try:
            bad = z.testzip()
        except (zipfile.BadZipFile, OSError, EOFError, ValueError):
            bad = '?'
        if bad:
            _reject(ErrorCode.FILE_CORRUPT, 'The workbook package is damaged (checksum error).')
        for i in infos:
            if i.filename.lower().endswith(('.xml', '.rels', '.vml')) and _declares_dtd(z, i):
                _reject(ErrorCode.FILE_CORRUPT, 'The workbook contains an XML document type declaration (DTD), which Excel files never '
                        'use; it is refused for safety. Re-save the file in Excel and upload it again.', part=i.filename[:120])
        ctypes = z.read('[Content_Types].xml').decode('utf-8', 'replace')
        fmt = 'xlsm' if 'macroEnabled' in ctypes else 'xlsx'
        macro_parts = sorted(n for n in names if n.lower().endswith('vbaproject.bin') or n.lower().startswith('xl/macrosheets/'))
        if fmt == 'xlsm' or macro_parts:
            # MVP scope (D21): macro-enabled or macro-containing workbooks are rejected outright; macros are never run.
            _reject(ErrorCode.MACROS_PRESENT, 'Workbooks with macros are not supported. Save a macro-free copy (.xlsx) and upload that.',
                    parts=macro_parts[:10])
        ext_parts = sorted(n for n in names if n.startswith('xl/externalLinks/'))
        rel_targets = []
        for n in names:
            if n.endswith('.rels'):
                txt = z.read(n).decode('utf-8', 'replace')
                for m in re.finditer(r'<Relationship\b[^>]*>', txt):
                    tag = m.group(0)
                    if re.search(r'Type="[^"]*/(externalLink|externalLinkPath|oleObject|frame)"', tag) and 'TargetMode="External"' in tag:
                        rel_targets.append(re.search(r'Target="([^"]*)"', tag).group(1)[:200] if 'Target=' in tag else '?')
        formula_refs = []
        for n in sorted(names):
            if n.startswith('xl/worksheets/') and n.endswith('.xml') and len(formula_refs) < 5:
                formula_refs += _external_formulas(z, n, 5 - len(formula_refs))
        if ext_parts or rel_targets or formula_refs:
            issues.append(_issue(Severity.high, 'file.external_reference', ErrorCode.EXTERNAL_REFERENCE, IssueClass.confirmed_defect,
                                 'The workbook refers to other files. Links are never followed; calculation is disabled for this file in the MVP.',
                                 src_id, blocks=['scenario', 'goal_seek', 'sensitivity', 'replay'],
                                 evidence={'external_link_parts': ext_parts[:10], 'external_targets': rel_targets[:10], 'formulas': formula_refs}))
        embedded = sorted(n for n in names if n.startswith(('xl/embeddings/', 'xl/activeX/')))
        if embedded:
            issues.append(_issue(Severity.low, 'file.embedded_objects', None, IssueClass.suspected_issue,
                                 'The workbook contains embedded objects. They are ignored and never opened.', src_id,
                                 evidence={'parts': embedded[:10]}))
    return fmt, issues


def inspect_pdf(path: Path, src_id: uuid.UUID) -> list[ValidationIssue]:
    data = path.read_bytes()
    if b'%%EOF' not in data[-4096:]:
        _reject(ErrorCode.FILE_CORRUPT, 'This PDF appears to be truncated or damaged.')
    if re.search(rb'/Encrypt\b', data):
        _reject(ErrorCode.FILE_ENCRYPTED, 'This PDF is encrypted or password-protected. Upload an unprotected copy.')
    issues = []
    if re.search(rb'/(JavaScript|JS|Launch|EmbeddedFile)\b', data):
        issues.append(_issue(Severity.low, 'file.active_content', None, IssueClass.suspected_issue,
                             'The PDF declares active content (scripts/attachments). It is never executed; only text is read.', src_id))
    return issues


def inspect_csv(path: Path) -> None:
    try:
        text = path.read_bytes().decode('utf-8-sig')
    except UnicodeDecodeError:
        _reject(ErrorCode.UNSUPPORTED_FORMAT, 'CSV files must be UTF-8 encoded.')
    lines = [l for l in text.splitlines() if l.strip()]
    if len(lines) < 2:
        _reject(ErrorCode.FILE_CORRUPT, 'The CSV needs a header row and at least one data row.')
    try:
        csv.Sniffer().sniff('\n'.join(lines[:20]), delimiters=',;\t|')
    except csv.Error:
        _reject(ErrorCode.UNSUPPORTED_FORMAT, 'Could not detect a CSV delimiter (comma, semicolon, tab or pipe).')


async def receive(upload: UploadFile, user_id: str, project_id: str, category: str) -> tuple[dict, Path]:
    """Validate and store. Returns (manifest_entry_without_version, stored_path). Raises AppError on rejection."""
    s = get_settings()
    if category not in CATEGORIES:
        _reject(ErrorCode.INVALID_REQUEST, f'Unknown category. Use one of: {", ".join(CATEGORIES)}.')
    kind, allowed = CATEGORIES[category]
    shown = display_filename(upload.filename)
    ext = Path(shown).suffix.lower()
    d = sources_dir(user_id, project_id); d.mkdir(parents=True, exist_ok=True)
    src_id = uuid.uuid4()
    tmp = ensure_within(d, d / f'.incoming-{src_id.hex}')
    h = hashlib.sha256(); size = 0; head = b''
    try:
        with open(tmp, 'xb') as f:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > s.max_upload_bytes:
                    _reject(ErrorCode.FILE_TOO_LARGE, f'The file exceeds the {s.max_upload_mb:g} MB limit.', 413)
                if len(head) < 4096: head += chunk[:4096 - len(head)]
                h.update(chunk); f.write(chunk)
            f.flush(); os.fsync(f.fileno())
        if size == 0:
            _reject(ErrorCode.FILE_EMPTY, 'The file is empty.')
        kindof = sniff(head)
        issues: list[ValidationIssue] = []
        if kindof == 'ole':
            raw = tmp.read_bytes()
            if 'EncryptionInfo'.encode('utf-16-le') in raw or b'EncryptedPackage' in raw or 'EncryptedPackage'.encode('utf-16-le') in raw:
                _reject(ErrorCode.FILE_ENCRYPTED, 'This workbook is password-protected. Upload an unprotected copy.')
            _reject(ErrorCode.UNSUPPORTED_FORMAT, 'Legacy binary Office files (.xls/.doc) are not supported. Save as .xlsx.')
        if kindof == 'zip':
            fmt, issues = inspect_xlsx(tmp, src_id)
        elif kindof == 'pdf':
            fmt = 'pdf'
        elif kindof == 'text':
            fmt = 'csv'
        else:
            _reject(ErrorCode.UNSUPPORTED_FORMAT, 'Unrecognised file type.')
        if ext not in EXT_FOR[fmt] and not (fmt == 'xlsm' and ext == '.xlsx'):
            label = 'plain text/CSV' if fmt == 'csv' else fmt.upper()
            _reject(ErrorCode.FILE_TYPE_MISMATCH, f'The file content is {label}, but the name ends with "{ext or "(none)"}".',
                    detected=fmt, extension=ext)
        if fmt not in allowed:
            _reject(ErrorCode.UNSUPPORTED_FORMAT, f'{fmt.upper()} is not accepted for {category.replace("_", " ")}.', detected=fmt)
        if fmt == 'pdf': issues = inspect_pdf(tmp, src_id)
        if fmt == 'csv': inspect_csv(tmp)
        final = ensure_within(d, d / f'{src_id.hex}.{fmt}')
        if final.exists():   # never overwrite an original
            _reject(ErrorCode.CONFLICT, 'Storage collision; please retry.', 409)
        os.replace(tmp, final)
        final.chmod(0o400)                                  # immutable original, owner-only
    except BaseException:
        if tmp.exists(): tmp.unlink()
        raise
    doc = SourceDocument(id=src_id, project_id=uuid.UUID(project_id), kind=kind, original_filename=shown, detected_format=fmt,
                         sha256=h.hexdigest(), size_bytes=size, storage_ref=f'sources/{final.name}', status=RunStatus.succeeded,
                         capability=CapabilityLevel.unassessed, issues=issues, uploaded_at=datetime.now(timezone.utc))
    eligible = not any(set(i.blocks) & {'scenario'} for i in issues) if kind is SourceKind.workbook or fmt in ('xlsx', 'xlsm') else None
    return {'category': category, 'document': doc.model_dump(mode='json'), 'active': True, 'calculation_eligible': eligible,
            'superseded_at': None, 'superseded_by': None}, final

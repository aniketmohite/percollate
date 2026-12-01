import hashlib, io, os, stat, zipfile
from pathlib import Path

import pytest

from tests.conftest import CSV, ENCRYPTED_PDF, OLE_ENCRYPTED, PDF, create_project, make_xlsx, upload

REAL_ENCRYPTED = Path(__file__).resolve().parents[2] / 'spikes/phase-1/fixtures/generated/W13_encrypted.xlsx'


@pytest.fixture
def ctx(client):
    client.post('/api/auth/register', json={'email': 'u@example.com', 'password': 'password-123'})
    return client, create_project(client)['id']


def code(r):
    return r.json()['error']['code']


def test_valid_xlsx_pdf_csv(ctx):
    c, pid = ctx
    r = upload(c, pid, 'Any Name.xlsx', make_xlsx()); assert r.status_code == 201, r.text
    e = r.json(); assert e['document']['detected_format'] == 'xlsx' and e['calculation_eligible'] is True
    assert e['document']['capability'] == 'unassessed' and e['document']['sha256'] == hashlib.sha256(make_xlsx()).hexdigest()
    assert upload(c, pid, 'rfs.pdf', PDF, 'tender_document').status_code == 201
    assert upload(c, pid, 'h.csv', CSV, 'auction_data').status_code == 201


def test_wrong_extension_signature_and_category(ctx):
    c, pid = ctx
    r = upload(c, pid, 'model.pdf', make_xlsx()); assert r.status_code == 422 and code(r) == 'FILE_TYPE_MISMATCH'
    r = upload(c, pid, 'rfs.xlsx', PDF, 'tender_document'); assert code(r) == 'FILE_TYPE_MISMATCH'
    r = upload(c, pid, 'model.xlsx', b'\x89PNG\r\n\x1a\n' + b'\x00\xff' * 100); assert code(r) == 'UNSUPPORTED_FORMAT'
    r = upload(c, pid, 'rfs.pdf', PDF, 'financial_workbook'); assert code(r) == 'UNSUPPORTED_FORMAT'
    r = upload(c, pid, 'x.xlsx', make_xlsx(), 'nonsense'); assert code(r) == 'INVALID_REQUEST'


def test_empty_oversized_corrupt(ctx):
    c, pid = ctx
    assert code(upload(c, pid, 'e.xlsx', b'')) == 'FILE_EMPTY'
    r = upload(c, pid, 'big.csv', b'a,b\n' + b'1,2\n' * 700_000, 'auction_data'); assert r.status_code == 413 and code(r) == 'FILE_TOO_LARGE'
    assert code(upload(c, pid, 't.xlsx', make_xlsx()[:300])) == 'FILE_CORRUPT'
    assert code(upload(c, pid, 'notwb.xlsx', _zip({'hello.txt': 'hi'}))) == 'FILE_CORRUPT'
    assert code(upload(c, pid, 'trunc.pdf', b'%PDF-1.4\n1 0 obj<<>>', 'tender_document')) == 'FILE_CORRUPT'


def test_encrypted_files_rejected(ctx):
    c, pid = ctx
    assert code(upload(c, pid, 'enc.xlsx', OLE_ENCRYPTED)) == 'FILE_ENCRYPTED'
    assert code(upload(c, pid, 'enc.pdf', ENCRYPTED_PDF, 'tender_document')) == 'FILE_ENCRYPTED'
    if REAL_ENCRYPTED.exists():                                  # real agile-encrypted OOXML from Phase 1
        assert code(upload(c, pid, 'real.xlsx', REAL_ENCRYPTED.read_bytes())) == 'FILE_ENCRYPTED'


def test_path_traversal_filename_is_metadata_only(ctx, env):
    c, pid = ctx
    r = upload(c, pid, '../../../../etc/passwd.xlsx', make_xlsx()); assert r.status_code == 201
    doc = r.json()['document']
    assert doc['original_filename'] == 'passwd.xlsx' and '..' not in doc['storage_ref']
    assert not (env.parent / 'etc').exists()
    stored = list(env.rglob(f"{doc['id'].replace('-', '')}.xlsx"))
    assert len(stored) == 1 and env in stored[0].parents


def test_unsafe_packages(ctx):
    c, pid = ctx
    r = upload(c, pid, 'macro.xlsm', make_xlsx({'xl/vbaProject.bin': b'\x00VBA'}, macro=True))
    assert r.status_code == 422 and code(r) == 'MACROS_PRESENT'                 # D21: rejected at upload
    r = upload(c, pid, 'hidden-macro.xlsx', make_xlsx({'xl/vbaProject.bin': b'\x00VBA'}))
    assert code(r) == 'MACROS_PRESENT'
    r = upload(c, pid, 'macro-type.xlsx', make_xlsx(macro=True))               # macro-enabled content type, misnamed
    assert code(r) == 'MACROS_PRESENT'
    ext = make_xlsx({'xl/externalLinks/externalLink1.xml': '<externalLink/>',
                     'xl/externalLinks/_rels/externalLink1.xml.rels': '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/externalLinkPath" Target="file:///C:/secret/other.xlsx" TargetMode="External"/></Relationships>'})
    e = upload(c, pid, 'ext.xlsx', ext).json()
    issue = next(i for i in e['document']['issues'] if i['code'] == 'EXTERNAL_REFERENCE')
    assert e['calculation_eligible'] is False and 'file:///C:/secret/other.xlsx' in issue['evidence']['external_targets']
    e = upload(c, pid, 'ext-formula.xlsx', make_xlsx(formula="'[other.xlsx]Sheet1'!A1*2")).json()
    assert e['calculation_eligible'] is False
    assert code(upload(c, pid, 'trav.xlsx', make_xlsx({'../evil.txt': 'x'}))) == 'FILE_CORRUPT'
    bomb = make_xlsx({'xl/media/zeros.bin': b'\x00' * (210 * 1024 * 1024)})
    assert len(bomb) < 2 * 1024 * 1024 and code(upload(c, pid, 'bomb.xlsx', bomb)) == 'ZIP_BOMB_SUSPECTED'


def test_replacement_and_original_integrity(ctx, env):
    c, pid = ctx
    v1 = upload(c, pid, 'model-v1.xlsx', make_xlsx()).json()
    v1_path = next(env.rglob(f"{v1['document']['id'].replace('-', '')}.xlsx"))
    run = c.post(f'/api/projects/{pid}/runs', json={'type': 'selftest'}).json()
    v2 = upload(c, pid, 'model-v2.xlsx', make_xlsx(formula='A1*4')).json()
    assert v2['version'] == 2 and v2['active'] is True
    srcs = c.get(f'/api/projects/{pid}/sources').json()
    old = next(s for s in srcs if s['document']['id'] == v1['document']['id'])
    assert old['active'] is False and old['superseded_by'] == v2['document']['id']
    kb = c.get(f'/api/projects/{pid}').json()['knowledge_base']
    assert kb['invalidations'][-1]['replaced_source'] == v1['document']['id']
    # the earlier run snapshot still references v1 by id + hash
    snap = c.get(f"/api/projects/{pid}/runs/{run['id']}").json()['input_snapshot']
    assert snap['sources'][0]['source_id'] == v1['document']['id'] and snap['sources'][0]['sha256'] == v1['document']['sha256']
    # original bytes unchanged and read-only
    assert hashlib.sha256(v1_path.read_bytes()).hexdigest() == v1['document']['sha256']
    assert not (v1_path.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    assert not list(env.rglob('.incoming-*'))                    # no leftover temp uploads (incl. rejected ones above)


def _zip(parts):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for n, x in parts.items(): z.writestr(n, x)
    return buf.getvalue()

import io, os, zipfile
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1]
# The whole test session ignores your .env (keys, prices, provider); only the opt-in live suites read it explicitly.
os.environ['PERCOLLATE_IGNORE_DOTENV'] = '1'

CSRF = {'X-Percollate-CSRF': '1'}
PROVIDER_ENV = {'OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'GEMINI_API_KEY', 'GOOGLE_API_KEY', 'DEEPSEEK_API_KEY',
                'OPENROUTER_API_KEY', 'GROQ_API_KEY'}


def _clear_caches():
    from app.core.config import get_settings
    from app.db.session import get_engine, get_sessionmaker
    get_settings.cache_clear(); get_engine.cache_clear(); get_sessionmaker.cache_clear()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv('PERCOLLATE_DATA_DIR', str(tmp_path / 'data'))
    monkeypatch.setenv('PERCOLLATE_SECRET_KEY', 'test-secret-not-for-production')
    monkeypatch.setenv('PERCOLLATE_ENGINE_SELFCHECK_ON_STARTUP', 'false')
    monkeypatch.setenv('PERCOLLATE_MAX_UPLOAD_MB', '2')
    monkeypatch.setenv('PERCOLLATE_RUN_TIMEOUT_SECONDS', '60')
    monkeypatch.setenv('PERCOLLATE_ENABLE_DIAGNOSTIC_JOBS', 'true')
    # Hermetic by default: no real LLM credentials reach the deterministic/mocked suite (live tests opt back in explicitly).
    for v in list(os.environ):
        if v in PROVIDER_ENV or (v.startswith('PERCOLLATE_LLM_') and v != 'PERCOLLATE_LLM_PROVIDER'):
            monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv('PERCOLLATE_LLM_PROVIDER', 'none')
    monkeypatch.setenv('PERCOLLATE_IGNORE_DOTENV', '1')          # your .env (keys, prices) never affects the deterministic suite
    _clear_caches()
    from app.auth import throttle; throttle.reset()
    from app.core import artefacts; artefacts.clear()
    cfg = Config(str(BACKEND / 'alembic.ini')); cfg.set_main_option('script_location', str(BACKEND / 'migrations'))
    command.upgrade(cfg, 'head')
    yield tmp_path / 'data'
    _clear_caches()


@pytest.fixture
def client(env):
    from app.main import create_app
    with TestClient(create_app(), headers=CSRF) as c:
        yield c


def new_client(app) -> TestClient:
    return TestClient(app, headers=CSRF)


@pytest.fixture
def two_users(env):
    from app.main import create_app
    app = create_app()
    with TestClient(app, headers=CSRF) as a, TestClient(app, headers=CSRF) as b:
        assert a.post('/api/auth/register', json={'email': 'alice@example.com', 'password': 'alice-password-1'}).status_code == 201
        assert b.post('/api/auth/register', json={'email': 'bob@example.com', 'password': 'bob-password-12'}).status_code == 201
        yield a, b


# ---------------------------------------------------------------- file builders (self-contained, no sample files)
def make_xlsx(extra: dict | None = None, content_types_extra: str = '', macro: bool = False, formula: str = 'A1*3') -> bytes:
    ct_main = ('application/vnd.ms-excel.sheet.macroEnabled.main+xml' if macro
               else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml')
    parts = {
        '[Content_Types].xml': f'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="{ct_main}"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>{content_types_extra}</Types>',
        '_rels/.rels': '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        'xl/workbook.xml': '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Any" sheetId="1" r:id="rId1"/></sheets></workbook>',
        'xl/_rels/workbook.xml.rels': '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        'xl/worksheets/sheet1.xml': f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1"><v>2</v></c></row><row r="2"><c r="A2"><f>{formula}</f><v>6</v></c></row></sheetData></worksheet>',
    }
    parts.update(extra or {})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, x in parts.items(): z.writestr(n, x)
    return buf.getvalue()


PDF = b'%PDF-1.4\n1 0 obj<< /Type /Catalog >>endobj\ntrailer<< /Root 1 0 R >>\n%%EOF\n'
ENCRYPTED_PDF = b'%PDF-1.4\n1 0 obj<< /Type /Catalog >>endobj\ntrailer<< /Root 1 0 R /Encrypt 2 0 R >>\n%%EOF\n'
OLE_ENCRYPTED = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\x00' * 504 + 'EncryptionInfo'.encode('utf-16-le') + b'\x00' * 512
CSV = b'Tender,Bidder,Tariff\nT1,Alpha,2.55\nT1,Beta,2.57\n'


def create_project(c, name='Project'):
    r = c.post('/api/projects', json={'name': name}); assert r.status_code == 201, r.text
    return r.json()


def upload(c, pid, name, data, category='financial_workbook'):
    return c.post(f'/api/projects/{pid}/sources', data={'category': category}, files={'file': (name, data, 'application/octet-stream')})

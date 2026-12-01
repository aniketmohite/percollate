import shutil

import pytest

from app.calc import libreoffice as lo


def test_health(client):
    assert client.get('/api/health').json()['status'] == 'ok'


def test_readiness_reports_db_and_engine_separately(client):
    r = client.get('/api/readiness').json()
    assert r['database']['available'] is True and r['database']['revision'] == '0001_initial'
    assert r['calculation_engine']['available'] is False and r['calculation_engine']['status'] == 'disabled'
    assert r['status'] == 'degraded' and r['capabilities'] == {'accounts_projects_uploads': True, 'calculations': False, 'ai_assistant': False,
                                                                'ocr_scanned_pages': r['ocr']['available']}      # Phase 5 closure: OCR reported separately
    assert r['ai_assistant']['available'] is False and 'PERCOLLATE_LLM_PROVIDER' in r['ai_assistant']['detail'] and r['ai_assistant']['model'] is None


def test_readiness_reports_ai_presence_without_echoing_credentials(client, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setenv('PERCOLLATE_LLM_PROVIDER', 'openai'); monkeypatch.setenv('PERCOLLATE_LLM_MODEL', 'some-model')
    monkeypatch.setenv('PERCOLLATE_LLM_API_KEY', 'sk-test-SECRET-VALUE-123'); get_settings.cache_clear()
    r = client.get('/api/readiness')
    assert r.json()['ai_assistant']['available'] is True and r.json()['capabilities']['ai_assistant'] is True
    assert 'SECRET-VALUE' not in r.text and 'sk-test' not in r.text


def test_missing_engine_degrades(env, monkeypatch):
    monkeypatch.setattr(lo, 'find_soffice', lambda: None)
    r = lo.self_check()
    assert r['available'] is False and r['status'] == 'missing' and 'brew install' in r['detail']


@pytest.mark.skipif(lo.find_soffice() is None, reason='LibreOffice not installed')
def test_real_engine_canary_passes(env):
    r = lo.self_check()
    assert r['status'] == 'ok' and r['available'] is True and r['canary_value'] == 6.0, r


@pytest.mark.skipif(lo.find_soffice() is None, reason='LibreOffice not installed')
def test_canary_detects_cache_trusting_engine(env, monkeypatch, tmp_path):
    bad = tmp_path / 'bad.xcu'
    bad.write_text(lo.HARDENED.read_text().replace('<prop oor:name="OOXMLRecalcMode" oor:op="fuse"><value>0</value>',
                                                     '<prop oor:name="OOXMLRecalcMode" oor:op="fuse"><value>1</value>'))
    monkeypatch.setattr(lo, 'HARDENED', bad)
    r = lo.self_check()
    assert r['available'] is False and r['canary_value'] == 999.0, r

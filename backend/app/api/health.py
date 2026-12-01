from fastapi import APIRouter
from sqlalchemy import text

from app.calc.libreoffice import engine_state
from app.contracts.models import CONTRACT_VERSION
from app.core.config import get_settings
from app.db.session import get_engine

router = APIRouter(tags=['health'])
HEAD_REVISION = '0001_initial'


@router.get('/health')
def health():
    return {'status': 'ok', 'contract_version': CONTRACT_VERSION}


@router.get('/readiness')
def readiness():
    db = {'available': False}
    try:
        with get_engine().connect() as c:
            rev = c.execute(text('SELECT version_num FROM alembic_version')).scalar()
            db = {'available': rev == HEAD_REVISION, 'revision': rev,
                  'detail': 'ok' if rev == HEAD_REVISION else f'migrations not at head ({HEAD_REVISION}); run: alembic upgrade head'}
    except Exception as e:
        db = {'available': False, 'detail': 'database not initialised; run: alembic upgrade head' if 'alembic_version' in str(e) else 'database unavailable'}
    eng = engine_state()
    calc = {'available': bool(eng.get('available')), **{k: v for k, v in eng.items() if k != 'available'}}
    overall = 'ready' if db['available'] and calc['available'] else ('degraded' if db['available'] else 'unavailable')
    from app.llm.settings_store import server_summary
    srv = server_summary()                                                 # presence only: never credential values
    ai = {'available': srv['configured'], 'scope': 'server configuration', 'provider': srv.get('provider'), 'provider_label': srv.get('provider_label'),
          'model': srv.get('model'), 'detail': srv['detail']}
    ai_ok = srv['configured']
    from app.tender.ocr import status as ocr_status
    ocr = _ocr_cached(ocr_status)
    return {'status': overall, 'database': db, 'calculation_engine': calc, 'ai_assistant': ai, 'ocr': ocr,
            'capabilities': {'accounts_projects_uploads': db['available'], 'calculations': db['available'] and calc['available'],
                             'ai_assistant': db['available'] and ai_ok, 'ocr_scanned_pages': ocr['available']}}


_OCR_CACHE: dict = {}


def _ocr_cached(fn):
    """Binary presence/version are checked at most once a minute (subprocess calls); the enable flag is read every time."""
    import time
    s = get_settings()
    key = bool(s.ocr_enabled)
    hit = _OCR_CACHE.get(key)
    if hit and time.time() - hit[0] < 60: return hit[1]
    v = fn(); _OCR_CACHE[key] = (time.time(), v); return v

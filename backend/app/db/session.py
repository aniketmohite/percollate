"""SQLAlchemy engine/session with SQLite pragmas: foreign keys ON, WAL, busy timeout. Short transactions only."""
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


def _sqlite_pragmas(dbapi_conn, _record):
    cur = dbapi_conn.cursor()
    cur.execute('PRAGMA foreign_keys=ON')
    cur.execute('PRAGMA journal_mode=WAL')
    cur.execute('PRAGMA busy_timeout=5000')
    cur.execute('PRAGMA synchronous=NORMAL')
    cur.close()


def make_engine(url: str) -> Engine:
    eng = create_engine(url, connect_args={'check_same_thread': False, 'timeout': 5} if url.startswith('sqlite') else {},
                        pool_pre_ping=True, hide_parameters=True)        # errors/logs never contain bound values (emails, hashes)
    if url.startswith('sqlite'):
        event.listen(eng, 'connect', _sqlite_pragmas)
    return eng


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return make_engine(s.db_url)


@lru_cache
def get_sessionmaker() -> sessionmaker:
    return sessionmaker(bind=get_engine(), expire_on_commit=False, autoflush=False)


def get_db():
    db: Session = get_sessionmaker()()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope():
    db: Session = get_sessionmaker()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

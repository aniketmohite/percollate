import threading

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.models import Project, Run, User
from app.db.session import get_engine, session_scope


def test_fresh_migration_creates_exactly_three_tables(env):
    tables = set(inspect(get_engine()).get_table_names())
    assert tables == {'users', 'projects', 'runs', 'alembic_version'}
    with get_engine().connect() as c:
        assert c.execute(text('PRAGMA journal_mode')).scalar() == 'wal'
        assert c.execute(text('PRAGMA foreign_keys')).scalar() == 1
        assert c.execute(text('PRAGMA busy_timeout')).scalar() == 5000
    idx = {i['name'] for t in ('projects', 'runs') for i in inspect(get_engine()).get_indexes(t)}
    assert {'ix_projects_user_id', 'ix_runs_project_id', 'ix_runs_status'} <= idx


def test_unique_and_normalised_email(env):
    with session_scope() as db: db.add(User(email='a@x.io', password_hash='h'))
    with pytest.raises(IntegrityError):
        with session_scope() as db: db.add(User(email='a@x.io', password_hash='h'))
    with pytest.raises(IntegrityError):                       # check constraint: stored e-mails must be lower-case
        with session_scope() as db: db.add(User(email='Upper@x.io', password_hash='h'))


def test_foreign_keys_enforced(env):
    with pytest.raises(IntegrityError):
        with session_scope() as db: db.add(Project(user_id='f' * 32, name='orphan', file_manifest={}, knowledge_base={}))
    with pytest.raises(IntegrityError):
        with session_scope() as db: db.add(Run(project_id='e' * 32, type='selftest', input_snapshot={}, execution_metadata={}))


def test_status_check_constraint(env):
    with session_scope() as db:
        u = User(email='s@x.io', password_hash='h'); db.add(u); db.flush()
        p = Project(user_id=u.id, name='p', file_manifest={}, knowledge_base={}); db.add(p); db.flush(); pid = p.id
    with pytest.raises(IntegrityError):
        with session_scope() as db: db.add(Run(project_id=pid, type='selftest', status='done', input_snapshot={}, execution_metadata={}))


def test_persistence_and_cascade(env):
    with session_scope() as db:
        u = User(email='p@x.io', password_hash='h'); db.add(u); db.flush()
        p = Project(user_id=u.id, name='p', file_manifest={'sources': []}, knowledge_base={'k': 1}); db.add(p); db.flush()
        db.add(Run(project_id=p.id, type='selftest', input_snapshot={'a': 1}, execution_metadata={})); pid = p.id; uid = u.id
    with session_scope() as db:
        assert db.get(Project, pid).knowledge_base == {'k': 1}
        db.delete(db.get(User, uid))
    with session_scope() as db:
        assert db.query(Run).count() == 0 and db.query(Project).count() == 0


def test_concurrent_short_transactions(env):
    with session_scope() as db:
        u = User(email='c@x.io', password_hash='h'); db.add(u); db.flush(); uid = u.id
    errors = []
    def work(i):
        try:
            for j in range(10):
                with session_scope() as db: db.add(Project(user_id=uid, name=f'p{i}-{j}', file_manifest={}, knowledge_base={}))
        except Exception as e: errors.append(e)
    ts = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert not errors
    with session_scope() as db: assert db.query(Project).count() == 80

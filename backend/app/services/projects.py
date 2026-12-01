"""Ownership-scoped data access. Every lookup takes the authenticated user; foreign or unknown ids look identical (404)."""
import re
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import not_found
from app.db.models import Project, Run, User

_ID = re.compile(r'^[0-9a-f]{32}$')


def owned_project(db: Session, user: User, project_id: str) -> Project:
    if not _ID.match(project_id or ''):
        raise not_found('Project')
    p = db.execute(select(Project).where(Project.id == project_id, Project.user_id == user.id, Project.status == 'active')).scalar_one_or_none()
    if p is None:
        raise not_found('Project')
    return p


def owned_run(db: Session, user: User, project_id: str, run_id: str) -> Run:
    p = owned_project(db, user, project_id)
    if not _ID.match(run_id or ''):
        raise not_found('Run')
    r = db.execute(select(Run).where(Run.id == run_id, Run.project_id == p.id)).scalar_one_or_none()
    if r is None:
        raise not_found('Run')
    return r


def active_sources(project: Project) -> list[dict]:
    return [e for e in (project.file_manifest or {}).get('sources', []) if e.get('active')]

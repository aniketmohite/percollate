from datetime import datetime

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import current_user
from app.contracts.models import ErrorCode
from app.core.errors import AppError
from app.db.models import Project, Run, User
from app.db.session import get_db
from app.services.projects import owned_project
from app.storage.paths import remove_project_tree

router = APIRouter(prefix='/projects', tags=['projects'])


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra='forbid')        # a client-supplied user_id is rejected, never trusted
    name: str = Field(min_length=1, max_length=200)

    @field_validator('name')
    @classmethod
    def _strip(cls, v):
        v = ' '.join(v.split())
        if not v: raise ValueError('name must not be blank')
        return v


class ProjectOut(BaseModel):
    id: str
    name: str
    status: str
    created_at: datetime
    updated_at: datetime
    sources: list[dict]
    knowledge_base: dict


def out(p: Project) -> ProjectOut:
    return ProjectOut(id=p.id, name=p.name, status=p.status, created_at=p.created_at, updated_at=p.updated_at,
                      sources=(p.file_manifest or {}).get('sources', []), knowledge_base=p.knowledge_base or {})


@router.post('', status_code=201, response_model=ProjectOut)
def create(body: ProjectIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = Project(user_id=user.id, name=body.name, file_manifest={'sources': []}, knowledge_base={'analyses': {}, 'invalidations': []})
    db.add(p); db.commit()
    return out(p)


@router.get('', response_model=list[ProjectOut])
def list_(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Project).where(Project.user_id == user.id, Project.status == 'active').order_by(Project.created_at.desc())).scalars()
    return [out(p) for p in rows]


@router.get('/{project_id}', response_model=ProjectOut)
def get(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return out(owned_project(db, user, project_id))


@router.patch('/{project_id}', response_model=ProjectOut)
def rename(project_id: str, body: ProjectIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id); p.name = body.name; db.commit()
    return out(p)


@router.delete('/{project_id}', status_code=204)
def delete(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    busy = db.execute(select(Run.id).where(Run.project_id == p.id, Run.status.in_(('pending', 'running')))).first()
    if busy:
        raise AppError(ErrorCode.CONFLICT, 'This project has runs in progress. Wait for them to finish before deleting.', 409)
    p.status = 'deleting'; db.commit()                      # hide immediately
    remove_project_tree(user.id, p.id)
    db.delete(p); db.commit()                               # runs cascade
    return Response(status_code=204)

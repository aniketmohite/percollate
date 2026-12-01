from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import current_user
from app.contracts.models import CONTRACT_VERSION, ErrorCode
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.models import Run, User
from app.db.session import get_db
from app.services.projects import active_sources, owned_project, owned_run
from app.workers.jobs import JOBS

router = APIRouter(prefix='/projects/{project_id}/runs', tags=['runs'])


class SelftestParams(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: Literal['succeed', 'fail', 'block', 'sleep', 'allocate'] = 'succeed'
    seconds: float = Field(1.0, ge=0, le=600)
    values: list[float] = Field(default_factory=lambda: [1, 2, 3], max_length=100)
    tag: str = Field('', max_length=40)


class RunIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    type: Literal['selftest']                      # registered job types only
    params: SelftestParams = Field(default_factory=SelftestParams)


class RunOut(BaseModel):
    id: str
    project_id: str
    type: str
    status: str
    input_snapshot: dict
    results: dict | None
    execution_metadata: dict
    error: dict | None
    created_at: datetime
    updated_at: datetime
    progress: dict | None = None


def out(r: Run) -> RunOut:
    return RunOut(**{k: getattr(r, k) for k in RunOut.model_fields if k != 'progress'})


def _progress(user, r: Run):
    if r.status != 'running': return None
    import json
    from app.storage.paths import run_dir
    f = run_dir(user.id, r.project_id, r.id) / 'tmp' / 'progress.json'
    try: return json.loads(f.read_text())
    except (OSError, ValueError): return None


@router.post('', status_code=202, response_model=RunOut)
def submit(project_id: str, body: RunIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.type == 'selftest' and not get_settings().enable_diagnostic_jobs:
        raise AppError(ErrorCode.INVALID_REQUEST, 'Diagnostic jobs are disabled.', 422)
    assert body.type in JOBS
    p = owned_project(db, user, project_id)
    snapshot = {'type': body.type, 'params': body.params.model_dump(), 'contract_version': CONTRACT_VERSION,
                'sources': [{'source_id': e['document']['id'], 'category': e['category'], 'version': e['version'],
                             'sha256': e['document']['sha256'], 'storage_ref': e['document']['storage_ref']} for e in active_sources(p)]}
    r = Run(project_id=p.id, type=body.type, status='pending', input_snapshot=snapshot, execution_metadata={})
    db.add(r); db.commit()
    request.app.state.runs.submit(r.id)
    return out(r)


class RunSummary(BaseModel):
    """Run status without inputs or results: what the bid journey needs to follow its automatic analyses after a page reload."""
    id: str
    type: str
    status: str
    source_id: str | None
    error: dict | None
    created_at: datetime
    updated_at: datetime


def summary(r: Run) -> RunSummary:
    src = (r.input_snapshot or {}).get('source') or {}
    return RunSummary(id=r.id, type=r.type, status=r.status, source_id=src.get('source_id'), error=r.error, created_at=r.created_at, updated_at=r.updated_at)


@router.get('', response_model=list[RunOut] | list[RunSummary])
def list_(project_id: str, summary_only: bool = Query(False, alias='summary'), user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    rows = db.execute(select(Run).where(Run.project_id == p.id).order_by(Run.created_at.desc())).scalars()
    return [summary(r) for r in rows] if summary_only else [out(r) for r in rows]


@router.get('/{run_id}', response_model=RunOut)
def get(project_id: str, run_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = owned_run(db, user, project_id, run_id)
    o = out(r); o.progress = _progress(user, r)
    return o


@router.post('/{run_id}/cancel', response_model=RunOut)
def cancel(project_id: str, run_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Cancel a pending or running AI assistant run, bid simulation or tender/market analysis. Other calculations stop at their time limit."""
    from app.workers.runner import CANCELLABLE
    r = owned_run(db, user, project_id, run_id)
    if r.type != 'agent' and r.type not in CANCELLABLE:
        raise AppError(ErrorCode.CONFLICT, 'This calculation cannot be cancelled; it stops at its time limit.', 409)
    if r.status not in ('pending', 'running'):
        raise AppError(ErrorCode.CONFLICT, f'The run is already {r.status}.', 409)
    if r.type == 'agent': request.app.state.agents.cancel(r.id)
    else: request.app.state.runs.cancel(r.id)
    db.refresh(r)
    return out(r)

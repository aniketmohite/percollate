"""AI assistant endpoint. The agent runs in a bounded background pool against the requesting user's effective provider
configuration (their own AI settings, else the server's). Results (answer, tool trace, usage, cost) are stored in the runs table.
Without a usable configuration it fails fast - deterministic workbook features keep working and no answer is simulated."""
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.runs import out as run_out
from app.auth.deps import current_user
from app.contracts.models import CONTRACT_VERSION, ErrorCode
from app.core.errors import AppError
from app.db.models import Run, User
from app.db.session import get_db
from app.llm import LLMError
from app.workbook.service import _entry, _resolve

router = APIRouter(prefix='/projects/{project_id}/workbooks/{source_id}', tags=['agent'])
project_router = APIRouter(prefix='/projects/{project_id}', tags=['agent'])


class AskIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    question: str = Field(min_length=3, max_length=4000)
    use_history: bool = True


def _code(code: str) -> ErrorCode:
    try: return ErrorCode(code)
    except ValueError: return ErrorCode.LLM_UNAVAILABLE


@router.post('/agent', status_code=202)
def ask(project_id: str, source_id: str, body: AskIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, e, sid = _resolve(db, user, project_id, source_id); _entry(p, sid)
    try:
        got = request.app.state.llm_provider_factory(user.id)       # fail fast: configuration and credentials, no network call
    except LLMError as ex:
        raise AppError(_code(ex.code), ex.message, 422 if ex.code == 'LLM_ENDPOINT_BLOCKED' else 503)
    provider, caps = (got[0], got[1]) if isinstance(got, tuple) else (got, None)
    if caps is not None and caps.tools.supported is False:
        if hasattr(provider, 'close'): provider.close()
        raise AppError(ErrorCode.LLM_UNSUPPORTED_CAPABILITY, caps.agent_ready()[1], 422)
    if hasattr(provider, 'close'): provider.close()
    history = []
    if body.use_history:
        prev = db.execute(select(Run).where(Run.project_id == p.id, Run.type == 'agent', Run.status.in_(('succeeded', 'partial')))
                          .order_by(Run.created_at.desc()).limit(3)).scalars()
        for r in prev:
            ex = (r.results or {}).get('execution') or {}
            if r.input_snapshot.get('source', {}).get('source_id') == sid and ex.get('answer'):
                history.insert(0, {'q': ex['user_request'], 'a': ex['answer']})
    snap = {'source': {'source_id': sid, 'sha256': e['document']['sha256'], 'version': e['version']}, 'question': body.question,
            'history_turns': len(history), 'llm': {'provider': getattr(provider, 'provider_id', None), 'model': getattr(provider, 'model', None)},
            'contract_version': CONTRACT_VERSION}
    r = Run(project_id=p.id, type='agent', status='pending', input_snapshot=snap, execution_metadata={})
    db.add(r); db.commit()
    request.app.state.agents.submit(r.id, {'user_id': user.id, 'project_id': p.id, 'source_id': sid, 'sha256': e['document']['sha256']},
                                    body.question, history)
    return run_out(r)


PIN_CATEGORIES = ('tender_document', 'auction_data')


@project_router.post('/agent', status_code=202)
def ask_project(project_id: str, body: AskIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Project-level assistant (tender, market, bidding and - when analysed - the financial model). Pins every active source version."""
    from app.services.projects import owned_project
    from app.workbook import kb
    p = owned_project(db, user, project_id)
    try:
        got = request.app.state.llm_provider_factory(user.id)
    except LLMError as ex:
        raise AppError(_code(ex.code), ex.message, 422 if ex.code == 'LLM_ENDPOINT_BLOCKED' else 503)
    provider, caps = (got[0], got[1]) if isinstance(got, tuple) else (got, None)
    if caps is not None and caps.tools.supported is False:
        if hasattr(provider, 'close'): provider.close()
        raise AppError(ErrorCode.LLM_UNSUPPORTED_CAPABILITY, caps.agent_ready()[1], 422)
    if hasattr(provider, 'close'): provider.close()
    src = {e['category']: e for e in (p.file_manifest or {}).get('sources', []) if e.get('active')}
    wb = src.get('financial_workbook')
    wsid = wb['document']['id'] if wb and (kb.get(p, wb['document']['id']) or {}).get('status') == 'analyzed' else None
    pins = {c: src[c]['document']['sha256'] for c in PIN_CATEGORIES if c in src}
    if not wsid and not pins:
        raise AppError(ErrorCode.MAPPING_MISSING, 'Upload and analyse at least one source first.', 409)
    history = []
    if body.use_history:
        prev = db.execute(select(Run).where(Run.project_id == p.id, Run.type == 'agent', Run.status.in_(('succeeded', 'partial')))
                          .order_by(Run.created_at.desc()).limit(3)).scalars()
        for r in prev:
            ex = (r.results or {}).get('execution') or {}
            if r.input_snapshot.get('scope') == 'project' and ex.get('answer'): history.insert(0, {'q': ex['user_request'], 'a': ex['answer']})
    snap = {'scope': 'project', 'source': {'source_id': wsid, 'sha256': wb['document']['sha256'], 'version': wb['version']} if wsid else None,
            'pins': {c: {'source_id': src[c]['document']['id'], 'sha256': h, 'version': src[c]['version']} for c, h in pins.items()},
            'question': body.question, 'history_turns': len(history),
            'llm': {'provider': getattr(provider, 'provider_id', None), 'model': getattr(provider, 'model', None)}, 'contract_version': CONTRACT_VERSION}
    r = Run(project_id=p.id, type='agent', status='pending', input_snapshot=snap, execution_metadata={})
    db.add(r); db.commit()
    request.app.state.agents.submit(r.id, {'user_id': user.id, 'project_id': p.id, 'source_id': wsid, 'sha256': wb['document']['sha256'] if wsid else None,
                                           'pins': pins}, body.question, history)
    return run_out(r)

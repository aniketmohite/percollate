from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.auth.deps import current_user
from app.core.errors import not_found
from app.db.models import Project, User
from app.db.session import get_db
from app.services.projects import owned_project
from app.services.uploads import ADDITIVE_CATEGORIES, project_lock, receive
from app.storage.paths import ensure_within, sources_dir

router = APIRouter(prefix='/projects/{project_id}/sources', tags=['sources'])


@router.post('', status_code=201)
async def upload(project_id: str, category: str = Form(...), file: UploadFile = File(...),
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = owned_project(db, user, project_id)
    entry, _ = await receive(file, user.id, p.id, category)
    with project_lock(p.id):                       # serialise manifest updates for this project
        db.refresh(p)
        manifest = {'sources': [dict(e) for e in (p.file_manifest or {}).get('sources', [])]}
        kb = dict(p.knowledge_base or {'analyses': {}, 'invalidations': []})
        now = datetime.now(timezone.utc).isoformat()
        prior = [e for e in manifest['sources'] if e['category'] == category]
        entry['version'] = len(prior) + 1
        replaced = None
        for e in prior:
            if e['active'] and category not in ADDITIVE_CATEGORIES:
                e['active'] = False; e['superseded_at'] = now; e['superseded_by'] = entry['document']['id']; replaced = e['document']['id']
        manifest['sources'].append(entry)
        if category in ('tender_document', 'tender_amendment'):     # any tender text change makes the tender analysis stale
            tds = dict(kb.get('tenders', {}))
            for k in tds: tds[k] = {**tds[k], 'status': 'stale', 'stale_reason': 'tender documents changed'}
            kb['tenders'] = tds
        if replaced:
            analyses = dict(kb.get('analyses', {}))
            if category in analyses:
                analyses[category] = {**analyses[category], 'status': 'stale', 'stale_reason': 'source replaced'}
            kb['analyses'] = analyses
            wbs = dict(kb.get('workbooks', {}))
            if replaced in wbs:                                  # workbook knowledge for the old version is now stale
                wbs[replaced] = {**wbs[replaced], 'status': 'stale', 'stale_reason': 'source replaced', 'superseded_by': entry['document']['id']}
            kb['workbooks'] = wbs
            for sec in ('markets',):
                d = dict(kb.get(sec, {}))
                if replaced in d: d[replaced] = {**d[replaced], 'status': 'stale', 'stale_reason': 'source replaced', 'superseded_by': entry['document']['id']}
                kb[sec] = d
            kb['invalidations'] = list(kb.get('invalidations', [])) + [
                {'category': category, 'replaced_source': replaced, 'new_source': entry['document']['id'], 'at': now}]
        p.file_manifest = manifest; p.knowledge_base = kb
        db.commit()
    return entry


@router.get('')
def list_(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return owned_project(db, user, project_id).file_manifest.get('sources', [])


@router.get('/{source_id}/download')
def download(project_id: str, source_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p: Project = owned_project(db, user, project_id)
    e = next((e for e in p.file_manifest.get('sources', []) if e['document']['id'].replace('-', '') == source_id.replace('-', '')), None)
    if e is None:
        raise not_found('Source')
    d = sources_dir(user.id, p.id)
    path = ensure_within(d, d / e['document']['storage_ref'].split('/', 1)[1])
    if not path.exists():
        raise not_found('Source')
    return FileResponse(path, filename=e['document']['original_filename'], media_type='application/octet-stream')

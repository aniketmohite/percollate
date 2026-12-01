"""Isolated local storage. Every path is built from server-generated hex ids only; user input never becomes a path."""
import re
import shutil
from pathlib import Path

from app.core.config import get_settings

_HEX = re.compile(r'^[0-9a-f]{32}$')


def _check(*ids: str) -> None:
    for i in ids:
        if not _HEX.match(i or ''):
            raise ValueError('invalid internal identifier')


def user_dir(user_id: str) -> Path:
    _check(user_id)
    return get_settings().data_dir / 'users' / user_id


def project_dir(user_id: str, project_id: str) -> Path:
    _check(project_id)
    return user_dir(user_id) / 'projects' / project_id


def sources_dir(user_id: str, project_id: str) -> Path:
    return project_dir(user_id, project_id) / 'sources'


def run_dir(user_id: str, project_id: str, run_id: str) -> Path:
    _check(run_id)
    return project_dir(user_id, project_id) / 'runs' / run_id


def ensure_within(base: Path, p: Path) -> Path:
    rb, rp = base.resolve(), p.resolve()
    if rb != rp and rb not in rp.parents:
        raise ValueError('path escapes storage root')
    return p


def remove_project_tree(user_id: str, project_id: str) -> None:
    d = project_dir(user_id, project_id)
    ensure_within(get_settings().data_dir, d)
    if d.exists():
        for f in d.rglob('*'):
            if f.is_file(): f.chmod(0o600)      # originals are 0444
        shutil.rmtree(d)


SAFE_NAME = re.compile(r'[^A-Za-z0-9._ ()&+-]')


def display_filename(name: str | None) -> str:
    """Metadata-only display name: strip directories and control chars. Never used to build a path."""
    base = (name or 'upload').replace('\\', '/').split('/')[-1]
    base = SAFE_NAME.sub('_', base).strip(' .') or 'upload'
    if len(base) > 200:                                     # truncate the stem, keep the extension (it decides the accepted type)
        stem, dot, ext = base.rpartition('.')
        base = (stem[:200 - len(ext) - 1] + '.' + ext) if dot and 0 < len(ext) <= 10 else base[:200]
    return base

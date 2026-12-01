"""FastAPI application: lifecycle, middleware, routers. Run: uv run uvicorn app.main:app --port 8000"""
import logging, uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api import agent, auth, bidding, health, projects, runs, sources, workbooks
from app.agent.loop import AgentManager
from app.auth.deps import enforce_csrf
from app.calc.libreoffice import run_self_check_async, set_state
from app.contracts.models import CONTRACT_VERSION
from app.core import datadir
from app.core.config import get_settings
from app.core.errors import install_handlers
from app.core.logging import configure_logging
from app.services.ai import provider_for_user
from app.workers.runner import RunManager, recover_interrupted

log = logging.getLogger('percollate')


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    s = get_settings(); s.data_dir.mkdir(parents=True, exist_ok=True)
    try:
        first = datadir.acquire(s.data_dir)          # one server per data directory, BEFORE any run state is touched
    except datadir.DataDirInUse as e:
        log.error('%s', e)
        raise
    try:
        if first:
            fixed = datadir.make_private(s.data_dir)
            if fixed: log.warning('restricted permissions of %d existing data files/directories to the owner', fixed)
            from app.core.config import ENV_FILES
            env_fixed = datadir.restrict_env_files(ENV_FILES)
            if env_fixed: log.warning('configuration file(s) %s were readable by other accounts; restricted to the owner', env_fixed)
            orphans = datadir.cleanup_orphans(s.data_dir)
            if orphans: log.warning('removed temporary files of %d runs interrupted by a previous process', orphans)
            try:
                n = recover_interrupted()
                if n: log.warning('marked %d interrupted runs as failed', n)
            except Exception:
                log.error('database not ready (run: alembic upgrade head); starting degraded')
    except BaseException:
        datadir.release(s.data_dir); raise
    app.state.runs = RunManager()
    if not hasattr(app.state, 'llm_provider_factory'): app.state.llm_provider_factory = provider_for_user
    app.state.agents = AgentManager(lambda uid: app.state.llm_provider_factory(uid), app.state.runs)
    from app.workers.runner import LIVE_SOURCES
    agents_live = lambda a=app.state.agents: set(a.cancels)
    LIVE_SOURCES.append(agents_live)
    if s.engine_selfcheck_on_startup: run_self_check_async()
    else: set_state(status='disabled', available=False, detail='self-check disabled by configuration')
    log.info('started env=%s workers=%d contracts=%s', s.env, app.state.runs.workers, CONTRACT_VERSION)
    yield
    try:
        app.state.agents.shutdown()
        if agents_live in LIVE_SOURCES: LIVE_SOURCES.remove(agents_live)
        app.state.runs.shutdown(wait=True)   # in-flight runs finish (bounded by run timeout); queued ones are cancelled and recovered as interrupted on next start
    finally:
        datadir.release(s.data_dir)


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title='Percollate bid workbench API', version='0.2.0', lifespan=lifespan,
                  dependencies=[Depends(enforce_csrf)])
    app.add_middleware(CORSMiddleware, allow_origins=s.allowed_origins, allow_credentials=True,
                       allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'], allow_headers=['Content-Type', s.csrf_header])

    @app.middleware('http')
    async def request_id(request: Request, call_next):
        request.state.request_id = uuid.uuid4().hex[:12]
        resp = await call_next(request)
        resp.headers['X-Request-ID'] = request.state.request_id
        resp.headers['X-Content-Type-Options'] = 'nosniff'
        resp.headers['X-Frame-Options'] = 'DENY'
        resp.headers['Referrer-Policy'] = 'no-referrer'
        if 'cache-control' not in resp.headers: resp.headers['Cache-Control'] = 'no-store'   # project data is never cached by default
        return resp

    install_handlers(app)
    for r in (health.router, auth.router, projects.router, sources.router, runs.router, workbooks.router, agent.router, agent.project_router,
              bidding.tender, bidding.market, bidding.bid):
        app.include_router(r, prefix='/api')
    return app


app = create_app()

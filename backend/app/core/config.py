"""Typed configuration from environment variables (prefix PERCOLLATE_) and an optional .env file."""
import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix='PERCOLLATE_', env_file=(REPO_DIR / '.env', BACKEND_DIR / '.env'),
                                      env_file_encoding='utf-8', extra='ignore')

    env: str = 'development'
    data_dir: Path = REPO_DIR / 'data'
    database_url: str | None = None                    # default: sqlite:///<data_dir>/app.sqlite
    secret_key: str | None = None                      # default: generated once into <data_dir>/secret.key (0600)

    # sessions / cookies
    session_ttl_minutes: int = 720
    cookie_name: str = 'percollate_session'
    cookie_secure: bool = False                        # set true behind HTTPS
    cookie_samesite: str = 'lax'
    allowed_origins: list[str] = Field(default_factory=lambda: ['http://localhost:5173', 'http://127.0.0.1:5173'])
    csrf_header: str = 'X-Percollate-CSRF'

    # uploads
    max_upload_mb: float = 25.0
    max_zip_entries: int = 2000
    max_zip_uncompressed_mb: float = 200.0
    max_zip_ratio: float = 100.0

    # workers
    calc_workers: int = 2
    run_timeout_seconds: float = 120.0
    run_status_retry_seconds: float = 120.0            # how long a run keeps retrying a status write while the database is busy
    run_reconcile_seconds: float = 60.0                # lost-run check: runs no worker owns are marked interrupted (0 = off)
    run_max_memory_mb: int = 3072                      # resident memory of a run's process tree (job + LibreOffice/OCR); 0 = no limit
    enable_diagnostic_jobs: bool = False               # fixed 'selftest' job only; enable for tests/dev (D22)

    # workbook analysis limits
    wb_max_sheet_xml_mb: float = 300.0
    wb_max_sheets: int = 200
    wb_max_cells: int = 1_000_000
    wb_max_formulas: int = 300_000
    scenario_max_batch: int = 50

    # LLM provider (provider-agnostic, server-side only: chosen by the deployment, never by end users). None by default.
    llm_provider: str = 'none'                         # none | openai | anthropic | gemini | deepseek | openrouter | groq | openai_compatible | ollama | lmstudio
    llm_model: str | None = None                       # no default model: choose one your provider offers
    llm_api_key: str | None = None                     # the key for whichever provider is configured (same variable for all)
    llm_base_url: str | None = None                    # override the profile endpoint (administrator-trusted)
    llm_timeout_seconds: float = 120.0
    llm_max_tokens: int = 8192                         # maximum output tokens per model call
    llm_max_response_mb: float = 16.0                   # a provider response larger than this is refused (memory guard)
    llm_options: str = ''                              # JSON of allowlisted provider options, e.g. {"effort": "medium"} or {"temperature": 0}
    llm_pricing_table: str = ''                        # JSON {"provider:model": {"input_per_mtok": .., "output_per_mtok": .., "cached_input_per_mtok": ..}}
    llm_price_input_per_mtok: float | None = None      # pricing for the server-configured model
    llm_price_output_per_mtok: float | None = None
    llm_price_cached_input_per_mtok: float | None = None
    agent_workers: int = 2
    agent_max_tool_calls: int = 12
    agent_max_llm_calls: int = 14
    agent_max_input_tokens: int = 600_000
    agent_max_cost_usd: float = 2.00
    agent_timeout_seconds: float = 300.0
    semantic_use_llm: bool = True                      # AI second opinion on mappings when a provider is configured

    # tender / market analysis (Phase 5)
    tender_max_pages: int = 2000
    pdf_max_stream_mb: int = 64                         # one compressed PDF stream may expand to at most this (decompression-bomb guard)
    pdf_max_inflated_mb: int = 512                      # all PDF streams of one document together
    ocr_max_pixels: int = 50_000_000                    # OCR render size cap (A2 at 300 dpi is 35 M px); larger pages render at lower dpi
    page_image_max_pixels: int = 12_000_000             # page preview images (rendered in a separate bounded process)
    page_image_timeout_seconds: float = 30.0
    page_image_max_memory_mb: int = 1024
    api_cache_mb: int = 512                             # estimated memory of parsed analysis artefacts kept in the API process
    api_heavy_loads: int = 2                            # large artefacts parsed at the same time in the API process
    ocr_enabled: bool = True                           # local OCR for pages without reliable text; used only if a `tesseract` binary is installed
    market_max_rows: int = 50_000                       # Phase 6B: 200k rows parse to ~0.9 GB in the API process; real histories are thousands
    long_run_timeout_seconds: float = 600.0             # tender analysis (incl. AI stages) and bid simulation
    bid_max_scenarios: int = 220                        # LibreOffice recalculations per bid simulation

    # calculation engine
    soffice_path: str | None = None                    # default: autodetect
    engine_selfcheck_on_startup: bool = True
    engine_timeout_seconds: float = 60.0

    @field_validator('data_dir')
    @classmethod
    def _anchor(cls, v: Path) -> Path:
        # relative paths (e.g. './data' in .env) are relative to the repository root, not the process cwd
        return v if v.is_absolute() else (REPO_DIR / v).resolve()

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{(self.data_dir / 'app.sqlite').as_posix()}"

    @property
    def max_upload_bytes(self) -> int:
        return int(self.max_upload_mb * 1024 * 1024)


ENV_FILES = (REPO_DIR / '.env', BACKEND_DIR / '.env')


def dotenv_enabled() -> bool:
    """PERCOLLATE_IGNORE_DOTENV=1 (set by the test suites) makes configuration come from the process environment only."""
    return os.environ.get('PERCOLLATE_IGNORE_DOTENV') != '1'


def env_value(name: str, force_dotenv: bool = False) -> str | None:
    """Any variable from the environment, else from the git-ignored .env file(s) (used by the opt-in live test harness).
    force_dotenv lets the opt-in live test suites read .env while the rest of the test session ignores it."""
    v = os.environ.get(name)
    if v: return v
    if not dotenv_enabled() and not force_dotenv: return None
    from dotenv import dotenv_values
    for f in ENV_FILES:
        if f.exists():
            val = dotenv_values(f).get(name)
            if val: return val
    return None


@lru_cache
def get_settings() -> Settings:
    return Settings() if dotenv_enabled() else Settings(_env_file=None)

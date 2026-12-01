import { defineConfig, devices } from '@playwright/test'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))

// End-to-end tests against the REAL stack: FastAPI backend (fresh, isolated data dir), LibreOffice engine, Vite frontend.
// Separate ports (8765 / 5174) so a running dev setup is never touched. Hermetic runs pass no AI configuration (provider "none"):
// the assistant must report itself unavailable. AI configuration is server-side only (environment), never chosen in the UI.
const ROOT = path.resolve(here, '..')
export const RUN_DIR = path.join(here, 'e2e', '.run')
const API_PORT = Number(process.env.PERCOLLATE_E2E_API_PORT ?? 8765), WEB_PORT = Number(process.env.PERCOLLATE_E2E_WEB_PORT ?? 5174)
// Live mode (PERCOLLATE_E2E_LIVE=1): only e2e/live-ai.spec.ts runs and the backend uses the SAME standard configuration as the
// application - PERCOLLATE_LLM_PROVIDER / _MODEL / _API_KEY / _BASE_URL from its environment or the git-ignored .env.
const LIVE = process.env.PERCOLLATE_E2E_LIVE === '1'
const live = LIVE ? { PERCOLLATE_AGENT_MAX_COST_USD: process.env.PERCOLLATE_LIVE_CASE_CAP_USD ?? '0.5' }
                  : { PERCOLLATE_IGNORE_DOTENV: '1', PERCOLLATE_LLM_PROVIDER: 'none', PERCOLLATE_LLM_API_KEY: '' }

export default defineConfig({
  testDir: './e2e',
  testMatch: LIVE ? ['live-ai.spec.ts', 'phase5.spec.ts'] : ['workbench.spec.ts', 'live-ai.spec.ts', 'phase5.spec.ts', 'phase6a.spec.ts', 'phase6b.spec.ts', 'journey.spec.ts'],
  timeout: 6 * 60_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  globalSetup: './e2e/global-setup.ts',
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    viewport: { width: 1400, height: 900 },
    actionTimeout: 30_000,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], viewport: { width: 1400, height: 900 } } }],
  webServer: [
    {
      command: `rm -rf "${RUN_DIR}/data" && mkdir -p "${RUN_DIR}" && uv run alembic upgrade head && uv run uvicorn app.main:app --host 127.0.0.1 --port ${API_PORT} 2>&1 | tee "${RUN_DIR}/backend.log"`,
      cwd: path.join(ROOT, 'backend'),
      url: `http://127.0.0.1:${API_PORT}/api/health`,
      timeout: 120_000,
      reuseExistingServer: false,
      env: {
        PERCOLLATE_DATA_DIR: path.join(RUN_DIR, 'data'),
        PERCOLLATE_ALLOWED_ORIGINS: JSON.stringify([`http://127.0.0.1:${WEB_PORT}`, `http://localhost:${WEB_PORT}`]),
        ...live,
        PATH: process.env.PATH ?? '',
        HOME: process.env.HOME ?? '',
      },
    },
    {
      command: `npx vite --port ${WEB_PORT} --host 127.0.0.1 --strictPort`,
      url: `http://127.0.0.1:${WEB_PORT}`,
      timeout: 60_000,
      reuseExistingServer: false,
      env: { PERCOLLATE_API_URL: `http://127.0.0.1:${API_PORT}`, PATH: process.env.PATH ?? '' },
    },
  ],
})

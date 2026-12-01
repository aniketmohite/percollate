import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// LIVE natural-language workflows through the browser with a REAL model (opt-in: PERCOLLATE_E2E_LIVE=1).
// Provider, model and key are the backend's standard server configuration (PERCOLLATE_LLM_PROVIDER / _MODEL / _API_KEY in its
// environment or git-ignored .env) - the key never reaches the browser. Every number the model states is
// compared with an independent deterministic API calculation. Spend is added to the shared live budget ledger.
const LIVE = process.env.PERCOLLATE_E2E_LIVE === '1'
const here = path.dirname(fileURLToPath(import.meta.url))
const RUN = path.join(here, '.run')
const SHOTS = path.resolve(here, '..', '..', 'docs', 'phase-4', 'screenshots')
const LEDGER = path.resolve(here, '..', '..', 'tmp', 'live_spend.json')
const BUDGET = Number(process.env.PERCOLLATE_LIVE_BUDGET_USD ?? '5')
const CASE_CAP = Number(process.env.PERCOLLATE_LIVE_CASE_CAP_USD ?? '0.5')
const CSRF = { 'X-Percollate-CSRF': '1' }
const U = { email: `live-browser-${Date.now()}@example.com`, password: 'live-browser-pass-1' }

type Ledger = { entries: any[]; total_usd: number; unknown_cost_entries: number; budget_usd?: number }
function ledger(): Ledger { try { return JSON.parse(fs.readFileSync(LEDGER, 'utf8')) } catch { return { entries: [], total_usd: 0, unknown_cost_entries: 0 } } }
function spend(cs: string, cost: number | null, run?: any) {
  const d = ledger(); const ex = run?.results?.execution ?? {}
  d.entries.push({ at: new Date().toISOString(), source: 'playwright:live-ai', case: cs, model: ex.model ?? null, cost_usd: cost,
                   input_tokens: ex.input_tokens ?? null, output_tokens: ex.output_tokens ?? null, latency_ms: ex.duration_ms ?? null })
  if (cost == null) d.unknown_cost_entries = (d.unknown_cost_entries ?? 0) + 1; else d.total_usd = Math.round((d.total_usd + cost) * 1e6) / 1e6
  d.budget_usd = BUDGET; fs.mkdirSync(path.dirname(LEDGER), { recursive: true }); fs.writeFileSync(LEDGER, JSON.stringify(d, null, 2))
}
function guard() {
  const d = ledger()
  if (d.unknown_cost_entries) throw new Error('A live call had unknown cost - configure pricing before continuing.')
  if (d.total_usd + CASE_CAP > BUDGET) throw new Error(`Live budget would be exceeded ($${d.total_usd.toFixed(4)} of $${BUDGET}). Stopping for approval.`)
}
function nums(t: string) { return (t.match(/-?\d[\d,]*\.?\d*/g) ?? []).map((x) => Number(x.replace(/,/g, ''))) }
function mentions(t: string, v: number, pct: boolean, tol = 0.006) {
  const targets = pct ? [v * 100, v] : [v]
  return nums(t).some((n) => targets.some((x) => Math.abs(n - x) <= Math.max(1e-3, tol * Math.abs(x))))
}
async function waitRun(req: APIRequestContext, pid: string, rid: string, ms = 600_000) {
  const t0 = Date.now()
  for (;;) {
    const r = await (await req.get(`/api/projects/${pid}/runs/${rid}`)).json()
    if (!['pending', 'running'].includes(r.status)) return r
    if (Date.now() - t0 > ms) throw new Error('run timeout')
    await new Promise((res) => setTimeout(res, 700))
  }
}
async function login(page: Page) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(U.email); await page.getByLabel('Password').fill(U.password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Bid projects', exact: true })).toBeVisible()
}
async function shot(page: Page, name: string) {
  expect(await page.content()).not.toMatch(/\bsk-[A-Za-z0-9_-]{8,}/)            // no credential ever reaches the browser
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true })
}

test.describe.serial('LIVE model through the browser', () => {
  test.skip(!LIVE, 'live browser tests need PERCOLLATE_E2E_LIVE=1 with a configured provider')
  let pid = '', sid = '', base = '', wbUrl = ''

  async function askInUI(page: Page, q: string, label: string) {
    guard()
    await page.goto(`${wbUrl}?tab=assistant`)
    await page.getByLabel('Question').fill(q)
    const resp = page.waitForResponse((r) => r.url().endsWith('/agent') && r.request().method() === 'POST')
    await page.getByRole('button', { name: 'Ask' }).click()
    const rid = (await (await resp).json()).id
    const run = await waitRun(page.request, pid, rid)
    const ex = run.results?.execution ?? {}
    const probe = run.results?.capability_probe?.probe_cost_usd ?? 0
    spend(label, ex.estimated_cost_usd == null ? null : ex.estimated_cost_usd + probe, run)
    await expect(page.getByTestId('agent-answer').first()).toBeVisible({ timeout: 30_000 })
    return run
  }

  test('server-configured model is reported; no provider choice or key in the browser', async ({ page }) => {
    await page.goto('/register')
    await page.getByLabel('Email').fill(U.email); await page.getByLabel('Password').fill(U.password)
    await page.getByRole('button', { name: 'Create account' }).click()
    await expect(page.getByRole('heading', { name: 'Bid projects', exact: true })).toBeVisible()
    const r = await (await page.request.get('/api/readiness')).json()
    expect(r.ai_assistant.available).toBe(true)
    expect(typeof r.ai_assistant.model === 'string' && r.ai_assistant.model.length > 0).toBe(true)
    expect(JSON.stringify(r)).not.toMatch(/\bsk-[A-Za-z0-9_-]{8,}/)
    expect((await page.request.get('/api/ai/settings')).status()).toBe(404)                 // no user-facing AI settings
    await expect(page.getByRole('link', { name: 'AI settings' })).toHaveCount(0)
  })

  test('ambiguous IRR -> clarification with candidates (real model)', async ({ page }) => {
    await login(page)
    const req = page.request
    pid = (await (await req.post('/api/projects', { headers: CSRF, data: { name: 'Live browser verification' } })).json()).id
    const up = await req.post(`/api/projects/${pid}/sources`, { headers: CSRF, multipart: { category: 'financial_workbook',
      file: { name: 'e2e_model.xlsx', mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer: fs.readFileSync(path.join(RUN, 'fixtures', 'e2e_model.xlsx')) } } })
    sid = (await up.json()).document.id; base = `/api/projects/${pid}/workbooks/${sid}`; wbUrl = `/projects/${pid}/workbooks/${sid}`
    for (const s of ['analysis', 'baseline']) expect((await waitRun(req, pid, (await (await req.post(`${base}/${s}`, { headers: CSRF })).json()).id)).status).toBe('succeeded')
    const sem = await waitRun(req, pid, (await (await req.post(`${base}/semantic`, { headers: CSRF, data: { use_ai: false } })).json()).id)
    expect(sem.status).toBe('succeeded')
    const run = await askInUI(page, 'What is the equity IRR of this model?', 'browser:ambiguous_irr')
    const a: string = run.results.execution.answer ?? ''
    expect(run.status).toBe('blocked')
    expect(a.toUpperCase().startsWith('CLARIFICATION NEEDED')).toBe(true)
    expect(a).toContain('Summary!C4'); expect(a).toContain('Summary!C5')
    expect(run.results.execution.ungrounded_numbers).toEqual([])
    await shot(page, '18_live_ambiguity_clarification')
  })

  test('scenario: tariff 2.50 matches the independent calculation', async ({ page }) => {
    await login(page)
    const req = page.request
    for (const [c, cell] of [['equity_irr', 'Summary!C5'], ['project_irr', 'Summary!C4']])
      expect((await req.post(`${base}/semantic/concepts/${c}`, { headers: CSRF, data: { action: 'confirm', cell } })).status()).toBe(200)
    const ref = await waitRun(req, pid, (await (await req.post(`${base}/scenarios`, { headers: CSRF, data: { inputs: { 'Inputs!C5': { value: 2.5 } }, outputs: ['Summary!C5'] } })).json()).id)
    const expected = ref.results.scenarios[0].outputs['Summary!C5']
    const run = await askInUI(page, 'What is the equity IRR if the tariff is 2.50?', 'browser:scenario_250')
    const ex = run.results.execution
    expect(run.status).toBe('succeeded'); expect(ex.ungrounded_numbers).toEqual([])
    expect(mentions(ex.answer, expected, true)).toBe(true)
    expect(ex.tool_calls.map((t: any) => t.tool)).toContain('run_financial_scenario')
    const kids = await Promise.all((run.results.child_runs ?? []).map(async (k: string) => (await req.get(`/api/projects/${pid}/runs/${k}`)).json()))
    expect(kids.some((k: any) => JSON.stringify(k.input_snapshot.params.scenarios ?? []).includes('"Inputs!C5":2.5'))).toBe(true)
    await expect(page.getByTestId('agent-answer').first()).toContainText('run_financial_scenario')
    await shot(page, '19_live_scenario_answer')
  })

  test('goal seek: 14% equity IRR matches the independent goal seek', async ({ page }) => {
    await login(page)
    const req = page.request
    const ref = await waitRun(req, pid, (await (await req.post(`${base}/goal-seek`, { headers: CSRF, data: { input: 'Inputs!C5', output: 'Summary!C5', target: 0.14, lower: 1, upper: 8 } })).json()).id)
    const run = await askInUI(page, 'What tariff gives a 14% equity IRR?', 'browser:goal_seek_14')
    const ex = run.results.execution
    expect(run.status).toBe('succeeded'); expect(ex.ungrounded_numbers).toEqual([])
    expect(mentions(ex.answer, ref.results.solution, false, 0.002)).toBe(true)
    expect(ex.tool_calls.map((t: any) => t.tool)).toContain('find_target_value')
    await shot(page, '20_live_goal_seek_answer')
  })

  test('correction proposal stays unapproved until a human acts', async ({ page }) => {
    await login(page)
    const run = await askInUI(page, 'The revenue in CashFlow!H5 looks hard-coded. Propose a correction that restores the series formula.', 'browser:propose_correction')
    expect(['succeeded', 'partial']).toContain(run.status)
    expect(run.results.execution.tool_calls.map((t: any) => t.tool)).toContain('propose_correction')
    await page.goto(`${wbUrl}?tab=health`)
    const g = page.getByTestId('correction-group').first()
    await expect(g).toContainText('proposed by AI assistant')
    await expect(g).toContainText('proposed')
    await expect(g.getByRole('button', { name: 'Approve whole group' })).toBeVisible()
    const groups = (await (await page.request.get(base)).json()).correction_groups
    expect(groups.every((x: any) => x.status === 'proposed' && x.patches.every((it: any) => !it.patch.applied))).toBe(true)
    await shot(page, '21_live_ai_proposal_awaiting_approval')
  })
})

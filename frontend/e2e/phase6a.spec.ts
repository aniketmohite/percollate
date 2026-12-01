import { expect, test, type Page } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// Phase 6A: representative workflows through the real browser with UNFAMILIAR inputs only (development-generated fixtures:
// a rows-timeline model, an ambiguous model, a kW/MWh model, a cover-page tender, a scanned tender, an unsupported-mechanism
// tender, a multi-sheet auction workbook and an unrelated table). Screenshots go to the git-ignored run dir.
const here = path.dirname(fileURLToPath(import.meta.url))
const FX = path.join(here, '.run', 'p6a')
const SHOTS = path.join(here, '.run', 'phase6a-screenshots')
const stamp = Date.now()
const U = { email: `p6a-${stamp}@example.com`, password: 'unfamiliar-input-66' }
let meta: any = {}

async function shot(page: Page, name: string) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true }) }
async function login(page: Page) {
  await page.goto('/login'); await page.getByLabel('Email').fill(U.email); await page.getByLabel('Password').fill(U.password)
  await page.getByRole('button', { name: 'Sign in' }).click(); await expect(page.getByRole('heading', { name: 'Bid projects', exact: true })).toBeVisible()
}
const slot = (page: Page, title: string) => page.locator('section.slot').filter({ has: page.getByRole('heading', { name: title, exact: true }) })
/** Detailed evidence views behind the bid journey (/projects/:id/details/:section), opened by URL. */
const DETAIL: Record<string, string> = { Tender: 'tender', 'Financial model': 'model', Market: 'market', 'Bid decision': 'simulation', Simulation: 'simulation', Documents: 'documents' }
async function section(page: Page, name: string) {
  const id = page.url().match(/\/projects\/([^/?#]+)/)![1]
  await page.goto(`/projects/${id}/details/${DETAIL[name]}`)
}
/** Full-precision value behind a formatted figure. */
async function exact(loc: import('@playwright/test').Locator) { return (await loc.locator('[data-value]').first().getAttribute('data-value')) ?? '' }
async function newProject(page: Page, name: string, files: Record<string, string>) {
  await page.goto('/projects/new'); await page.getByLabel('Project name').fill(name)
  await page.getByRole('button', { name: 'Create project and add files' }).click(); await page.waitForURL(/\/files$/)
  const projectUrl = page.url().replace(/\/files$/, '')
  await section(page, 'Documents')
  for (const [title, f] of Object.entries(files)) {
    await slot(page, title).locator('input[type=file]').setInputFiles(path.join(FX, f))
    await expect(slot(page, title).getByText(f)).toBeVisible()
  }
  return projectUrl
}
async function analyseModel(page: Page) {
  await section(page, 'Financial model')
  await page.getByRole('button', { name: 'Analyse workbook' }).click()
  await expect(page.getByText('structural defects')).toBeVisible({ timeout: 90_000 })
  await page.getByRole('button', { name: 'Recalculate baseline' }).click()
  await expect(page.locator('.banner', { hasText: /Recalculated/ })).toBeVisible({ timeout: 180_000 })
  await page.getByRole('button', { name: 'Identify model concepts' }).click()
  await expect(page.getByText('What this model is')).toBeVisible({ timeout: 120_000 })
}
async function wbTab(page: Page, name: string) { await page.getByRole('tab', { name, exact: true }).click() }

test.describe.serial('Phase 6A unfamiliar-input workflows', () => {
  let p1 = ''
  test.beforeAll(() => {
    execFileSync('uv', ['run', 'python', '-m', 'tests.p6a.e2e_fixtures', FX], { cwd: path.resolve(here, '..', '..', 'backend'), stdio: 'inherit' })
    meta = JSON.parse(fs.readFileSync(path.join(FX, 'meta.json'), 'utf8'))
  })

  test('A: upload unfamiliar model/tender/auctions, follow progress, review concepts, run a scenario', async ({ page }) => {
    test.setTimeout(8 * 60_000)
    await page.goto('/register'); await page.getByLabel('Email').fill(U.email); await page.getByLabel('Password').fill(U.password)
    await page.getByRole('button', { name: 'Create account' }).click(); await expect(page.getByRole('heading', { name: 'Bid projects', exact: true })).toBeVisible()
    p1 = await newProject(page, 'P6A unfamiliar trio', { 'Financial model': 'p6a_V01.xlsx', 'Tender document': 'p6a_U7.pdf', 'Auction history': 'p6a_M6.xlsx' })
    await analyseModel(page)
    await shot(page, 'A1_model_concepts')
    await wbTab(page, 'Scenarios & goal seek')
    const sc = page.getByTestId('scenario-tool'); const c = meta.V01.cells
    await sc.locator('#sc-in-0').fill(c.tariff); await sc.getByLabel('New value').fill('2.6')
    await sc.getByRole('button', { name: 'Run scenario' }).click()
    await expect(sc.getByTestId('scenario-result')).toContainText('Fresh recalculation', { timeout: 120_000 })
    const row = sc.getByTestId('scenario-result').locator('tr', { hasText: c.equity_irr })
    await expect(async () => {                                                  // independent oracle, not the application's own output
      const v = Number(await exact(row.locator('td strong')))
      expect(Math.abs(v - meta.V01.eirr_at_2_6)).toBeLessThan(1e-6)   // the UI keeps the full-precision value; the API value matches to 1e-15
    }).toPass({ timeout: 60_000 })
    await shot(page, 'A2_scenario_matches_oracle')
  })

  test('B: review unfamiliar tender requirements (printed pages), resolve material interpretations', async ({ page }) => {
    test.setTimeout(6 * 60_000)
    await login(page); await page.goto(p1 + '/details/tender'); await section(page, 'Tender')
    await page.getByRole('button', { name: 'Analyse tender' }).click()
    const reqs = page.getByTestId('requirements'); await expect(reqs).toBeVisible({ timeout: 240_000 })
    await expect(reqs.locator('tr[data-req="min_bid_mw"]')).toContainText('40')
    await expect(reqs.locator('tr[data-req="price_band_pct"]')).toContainText('2.5')
    await expect(reqs.locator('tr[data-req="emd_per_mw"]')).toContainText(/conflict/i)            // corrigendum vs original value: the user decides
    await shot(page, 'B1_unfamiliar_requirements')
    const boxes = page.getByTestId('interpretations').locator('[data-testid^="interp-"]')
    const n = await boxes.count()
    for (let i = 0; i < n; i++) {
      const b = boxes.nth(i)
      if (await b.getByText('decided', { exact: true }).count()) continue
      await b.getByRole('button').filter({ hasNotText: /^p\.\s?\d/ }).first().click(); await expect(b.getByText('decided', { exact: true })).toBeVisible()   // skip evidence links
    }
    await expect(page.getByTestId('rules')).toContainText('ready')
    await shot(page, 'B2_interpretations_resolved')
  })

  test('C: market data quality, decisions, simulation shows insufficient evidence (not no-bid)', async ({ page }) => {
    test.setTimeout(12 * 60_000)
    await login(page); await page.goto(p1 + '/bid?tab=market')
    await page.getByRole('button', { name: 'Analyse data' }).click()
    const q = page.getByTestId('quality'); await expect(q).toBeVisible({ timeout: 60_000 })
    await expect(q).toContainText(/duplicate/i)
    await shot(page, 'C1_market_quality')
    const props = page.locator('[data-testid^="proposal-"]')                       // the user decides every proposed transformation
    for (let i = 0; i < await props.count(); i++) {
      const pr = props.nth(i)
      if (await pr.getByRole('button', { name: 'Accept' }).count()) {
        await pr.getByRole('button', { name: 'Accept' }).click(); await expect(pr.getByText('accepted')).toBeVisible({ timeout: 60_000 })
      }
    }
    await section(page, 'Bid decision')
    const st = page.getByTestId('bid-settings')
    await st.getByLabel('Bid capacity (MW)').fill('200'); await st.getByLabel('Target equity IRR (%)').fill('15')
    await st.getByRole('button', { name: 'Save settings' }).click()
    await page.getByRole('button', { name: 'Run bid simulation' }).click()
    const rec = page.getByTestId('recommendation'); await expect(rec).toBeVisible({ timeout: 10 * 60_000 })
    await expect(rec).toContainText('Insufficient evidence'); await expect(rec).not.toContainText('No bid')
    await expect(page.getByTestId('frontier-table')).toContainText(/of \d/)                       // historical replay ran (k of n)
    await expect(page.getByTestId('levers')).toHaveCount(0)                                          // no 'competitive ceiling' levers without evidence
    await expect(rec).not.toContainText('C&I')                                                        // the tender is not a C&I tender
    await shot(page, 'C2_insufficient_evidence')
  })

  test('D: resolve an ambiguous mapping in an unfamiliar model', async ({ page }) => {
    test.setTimeout(6 * 60_000)
    await login(page); await newProject(page, 'P6A ambiguous model', { 'Financial model': 'p6a_V06.xlsx' })
    await analyseModel(page)
    await wbTab(page, 'Assumptions & mappings')
    await page.getByRole('button', { name: /Needs confirmation/ }).click()
    const eq = page.getByTestId('concept-equity_irr'); await expect(eq.getByText('needs confirmation')).toBeVisible()
    await eq.locator('tr', { hasText: meta.V06.cells.equity_irr }).getByRole('button', { name: 'Use' }).click()
    await expect(eq.getByText('user-confirmed')).toBeVisible()
    await shot(page, 'D1_ambiguous_mapping_resolved')
  })

  test('E: confirm an OCR-derived value from a scanned tender', async ({ page }) => {
    test.setTimeout(6 * 60_000)
    await login(page); await newProject(page, 'P6A scanned tender', { 'Tender document': 'p6a_U1_scanned.pdf' })
    await section(page, 'Tender')
    await page.getByRole('button', { name: 'Analyse tender' }).click()
    const reqs = page.getByTestId('requirements'); await expect(reqs).toBeVisible({ timeout: 240_000 })
    const emd = reqs.locator('tr[data-req="emd_per_mw"]')
    await expect(emd).toContainText('OCR: check page'); await expect(emd).toContainText('INR 5 lakh per MW')
    await emd.getByRole('button', { name: 'Confirm' }).click()
    await expect(emd).toContainText('confirmed by you')
    await shot(page, 'E1_ocr_value_confirmed')
  })

  test('F: unsupported mechanism blocks; invalid auction file is recoverable', async ({ page }) => {
    test.setTimeout(6 * 60_000)
    await login(page); const url = await newProject(page, 'P6A blocked mechanism', { 'Tender document': 'p6a_U2a.pdf', 'Auction history': 'p6a_M5_unrelated.xlsx' })
    await section(page, 'Tender')
    await page.getByRole('button', { name: 'Analyse tender' }).click()
    await expect(page.getByTestId('interp-unsupported_mechanism')).toBeVisible({ timeout: 240_000 })
    await expect(page.getByTestId('interp-unsupported_mechanism')).toContainText(/uniform|clearing/i)
    await section(page, 'Bid decision')
    await page.getByRole('button', { name: 'Run bid simulation' }).click()
    await expect(page.locator('.banner', { hasText: /Blocked/ })).toBeVisible()
    await shot(page, 'F1_unsupported_mechanism_blocked')
    await page.goto(url + '/bid?tab=market'); await page.getByRole('button', { name: 'Analyse data' }).click()
    await expect(page.getByRole('alert')).toContainText(/No auction table was recognised/, { timeout: 60_000 })
    await shot(page, 'F2_invalid_auction_file')
    await page.goto(url + '/details/documents'); await slot(page, 'Auction history').locator('input[type=file]').setInputFiles(path.join(FX, 'p6a_M6.xlsx'))
    await expect(slot(page, 'Auction history').getByText('p6a_M6.xlsx')).toBeVisible()
    await page.goto(url + '/bid?tab=market'); await page.getByRole('button', { name: /Analyse data|Re-analyse data/ }).click()
    await expect(page.getByTestId('quality')).toBeVisible({ timeout: 60_000 })
    await shot(page, 'F3_recovered_with_valid_file')
  })

  test('G: a model in kW / INR per MWh is blocked with an explanation, never simulated', async ({ page }) => {
    test.setTimeout(8 * 60_000)
    await login(page); const url = await newProject(page, 'P6A unit mismatch', { 'Financial model': 'p6a_V03.xlsx', 'Tender document': 'p6a_U7.pdf', 'Auction history': 'p6a_M6.xlsx' })
    await analyseModel(page)
    await wbTab(page, 'Assumptions & mappings')
    await page.getByRole('button', { name: /Needs confirmation/ }).click()
    for (const [cid, key] of [['tariff', 'tariff'], ['capacity_ac_mw', 'mw']]) {
      const box = page.getByTestId(`concept-${cid}`)
      await box.locator('tr', { hasText: meta.V03.cells[key] }).getByRole('button', { name: 'Use' }).click()
      await expect(box.getByText('user-confirmed')).toBeVisible()
    }
    await page.goto(url + '/details/simulation')
    await expect(page.getByTestId('readiness')).toContainText(/does not convert units/, { timeout: 30_000 })
    await shot(page, 'G1_unit_mismatch_blocked')
  })
})

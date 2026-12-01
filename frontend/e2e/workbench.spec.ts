import { expect, test, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))

// Full user journey through the real backend + LibreOffice. Screenshots are evidence for docs/phase-4/PHASE_4_REPORT.md.
const FIX = path.join(here, '.run', 'fixtures')
const SHOTS = path.resolve(here, '..', '..', 'docs', 'phase-4', 'screenshots')
const stamp = Date.now()
const A = { email: `analyst-a-${stamp}@example.com`, password: 'correct-horse-42' }
const B = { email: `analyst-b-${stamp}@example.com`, password: 'battery-staple-42' }
let workbenchUrl = ''
let projectUrl = ''

async function shot(page: Page, name: string) {
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true })
}

async function register(page: Page, u: { email: string; password: string }) {
  await page.goto('/register')
  await page.getByLabel('Email').fill(u.email)
  await page.getByLabel('Password').fill(u.password)
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('heading', { name: 'Bid projects', exact: true })).toBeVisible()
}

async function tab(page: Page, name: string) {
  await page.getByRole('tab', { name }).click()
}
/** Detailed evidence views behind the bid journey (/projects/:id/details/:section), opened by URL. */
const DETAIL: Record<string, string> = { Tender: 'tender', 'Financial model': 'model', Market: 'market', 'Bid decision': 'simulation', Simulation: 'simulation', Documents: 'documents' }
async function section(page: Page, name: string) {
  const id = page.url().match(/\/projects\/([^/?#]+)/)![1]
  await page.goto(`/projects/${id}/details/${DETAIL[name]}`)
}
/** Full-precision value behind a formatted figure. */
async function exact(loc: import('@playwright/test').Locator) {
  return (await loc.locator('[data-value]').first().getAttribute('data-value')) ?? ''
}

test.describe.serial('Phase 4 workbench', () => {
  test('register, create project, upload, reject a non-workbook', async ({ page }) => {
    await register(page, A)
    await page.goto('/projects/new'); await page.getByLabel('Project name').fill('E2E 150 MW solar bid')
    await page.getByRole('button', { name: 'Create project and add files' }).click(); await page.waitForURL(/\/files$/)
    projectUrl = page.url().replace(/\/files$/, '')
    await section(page, 'Documents')
    const slot = page.locator('section.slot', { hasText: 'Financial model' })
    // error handling: a text file named .xlsx is refused at upload with a plain-language reason; nothing is stored
    await slot.locator('input[type=file]').setInputFiles(path.join(FIX, 'not_a_workbook.xlsx'))
    await expect(slot.getByRole('alert')).toContainText('plain text')
    await expect(slot.getByText('No file uploaded.')).toBeVisible()
    await shot(page, '01_invalid_upload_flagged')
    await slot.locator('input[type=file]').setInputFiles(path.join(FIX, 'e2e_model.xlsx'))
    await expect(slot.getByText('e2e_model.xlsx')).toBeVisible()
    await expect(slot.getByText(/^v1 ·/)).toBeVisible()
    // the earlier workbench URL (/projects/:id/workbooks/:sid) is kept and redirects into the workspace's Financial model section
    const href = (await slot.getByRole('link', { name: 'e2e_model.xlsx' }).getAttribute('href')) ?? ''
    workbenchUrl = `${projectUrl}/workbooks/${href.split('/sources/')[1].split('/')[0]}`
    await slot.getByRole('link', { name: /Open financial model/ }).click()
    await expect(page.getByRole('heading', { name: 'Financial model' })).toBeVisible()
    await expect(page.getByText('e2e_model.xlsx')).toBeVisible()
    await page.goto(workbenchUrl)
    await expect(page).toHaveURL(/\/model\?sid=/)
  })

  test('analyse, recalculate, identify concepts', async ({ page }) => {
    await login(page, A); await page.goto(workbenchUrl)
    await page.getByRole('button', { name: 'Analyse workbook' }).click()
    await expect(page.getByText('structural defects')).toBeVisible({ timeout: 60_000 })
    await page.getByRole('button', { name: 'Recalculate baseline' }).click()
    await expect(page.locator('.banner', { hasText: /Recalculated/ })).toBeVisible({ timeout: 120_000 })
    await page.getByRole('button', { name: 'Identify model concepts' }).click()
    await expect(page.getByText('What this model is')).toBeVisible({ timeout: 60_000 })
    await expect(page.getByText(/2 concepts need your confirmation/)).toBeVisible()
    await shot(page, '02_overview_after_semantic')
  })

  test('confirm ambiguous mappings', async ({ page }) => {
    await login(page, A); await page.goto(workbenchUrl)
    await tab(page, 'Assumptions & mappings')
    await page.getByRole('button', { name: /Needs confirmation \(2\)/ }).click()
    const eq = page.getByTestId('concept-equity_irr')
    await expect(eq.getByText('needs confirmation')).toBeVisible()
    await shot(page, '03_mappings_need_confirmation')
    await eq.locator('tr', { hasText: 'Summary!C5' }).getByRole('button', { name: 'Use' }).click()
    await expect(eq.getByText('user-confirmed')).toBeVisible()
    const pr = page.getByTestId('concept-project_irr')
    await pr.locator('tr', { hasText: 'Summary!C4' }).getByRole('button', { name: 'Use' }).click()
    await expect(pr.getByText('user-confirmed')).toBeVisible()
    await page.getByRole('button', { name: /^All/ }).click()
    await shot(page, '04_mappings_confirmed')
    // output concept cannot be confirmed onto a constant (it could be a target): explicit error, nothing changed
    const ti = page.getByTestId('concept-equity_irr')
    await ti.locator('.concept-head').click()
    if (!(await ti.getByPlaceholder(/Other cell/).isVisible())) await ti.locator('.concept-head').click()
    await ti.getByPlaceholder(/Other cell/).fill('Inputs!C5')
    await ti.getByRole('button', { name: 'Use this cell' }).click()
    await expect(ti.getByRole('alert')).toContainText('must be a formula')
  })

  test('inspect worksheet, formula, dependencies, finding highlight', async ({ page }) => {
    await login(page, A); await page.goto(workbenchUrl)
    await tab(page, 'Model health')
    const f = page.getByTestId('finding').filter({ hasText: 'CashFlow!H5' }).first()
    await expect(f).toContainText('confirmed defect')
    await f.getByRole('button', { name: 'CashFlow!H5' }).click()
    await expect(page.getByTestId('cell-detail')).toContainText('CashFlow!H5')
    await expect(page.getByTestId('cell-detail')).toContainText('Health findings at this cell')
    await expect(page.locator('.sheet td.finding').first()).toBeVisible()
    await shot(page, '05_inspector_finding_cell')
    await page.goto(`${workbenchUrl}?tab=inspector&cell=Summary!C5`)
    await expect(page.getByTestId('cell-detail')).toContainText('=IRR(')
    await expect(page.getByTestId('cell-detail')).toContainText('Recalculated')
    await expect(page.getByTestId('cell-detail')).toContainText('output: Equity IRR')
    await expect(page.locator('.sheet td.recalc').first()).toBeVisible()             // recalculated values shown although the file has none saved
    await expect(page.getByTestId('cell-detail').getByRole('button', { name: 'CashFlow!C12' })).toBeVisible()
    await shot(page, '06_inspector_formula_dependencies')
  })

  test('scenario, sensitivity batch, goal seek', async ({ page }) => {
    await login(page, A); await page.goto(workbenchUrl)
    await tab(page, 'Scenarios & goal seek')
    const sc = page.getByTestId('scenario-tool')
    await sc.locator('#sc-in-0').fill('Inputs!C5')
    await sc.getByLabel('New value').fill('2.5')
    await sc.getByRole('button', { name: 'Run scenario' }).click()
    await expect(sc.getByTestId('scenario-result')).toContainText('Summary!C5', { timeout: 120_000 })
    await expect(sc.getByTestId('scenario-result')).toContainText('Fresh recalculation')
    const bt = page.getByTestId('batch-tool')
    await bt.locator('#bt-in').fill('Inputs!C5')
    await bt.getByLabel('Values').fill('3.0, 3.4, 3.8')
    await bt.getByRole('button', { name: /Run 3 scenarios/ }).click()
    await expect(bt.getByTestId('scenario-result')).toContainText('3: 3.8', { timeout: 120_000 })
    const gs = page.getByTestId('goal-seek-tool')
    await gs.locator('#gs-in').fill('Inputs!C5')
    await gs.locator('#gs-out').fill('Summary!C5')
    await gs.getByLabel('Target').fill('0.14'); await gs.getByLabel('Lower bound').fill('2'); await gs.getByLabel('Upper bound').fill('6')
    await gs.getByRole('button', { name: 'Find value' }).click()
    await expect(gs.getByTestId('goal-seek-result')).toContainText('Solution:', { timeout: 240_000 })
    await expect(gs.getByTestId('goal-seek-result')).toContainText('recalculations')
    await shot(page, '07_financial_tools')
    // end-to-end consistency: feeding the reported solution back as a scenario must reproduce the target
    const solution = await exact(gs.getByTestId('gs-solution'))
    await sc.locator('#sc-in-0').fill('Inputs!C5')
    await sc.getByLabel('New value').fill(solution)
    await sc.getByRole('button', { name: 'Run scenario' }).click()
    await expect(sc.getByTestId('scenario-result')).toContainText(solution === '' ? 'x' : 'Fresh recalculation', { timeout: 120_000 })
    const row = sc.getByTestId('scenario-result').locator('tr', { hasText: 'Summary!C5' })
    await expect(async () => {
      const irr = Number(await exact(row.locator('td strong')))
      expect(Math.abs(irr - 0.14)).toBeLessThan(1e-5)
    }).toPass({ timeout: 120_000 })
    // invalid input: a formula cell cannot be used as a scenario input -> explicit error
    await sc.locator('#sc-in-0').fill('Summary!C5')
    await sc.getByLabel('New value').fill('1')
    await sc.getByRole('button', { name: 'Run scenario' }).click()
    await expect(sc.getByRole('alert')).toContainText(/formula|not an input|editable/i)
  })

  test('propose grouped correction, preview, approve, compare', async ({ page }) => {
    await login(page, A); await page.goto(workbenchUrl)
    await tab(page, 'Model health')
    const f = page.getByTestId('finding').filter({ hasText: 'CashFlow!H5' }).first()
    await f.getByRole('checkbox').check()
    await expect(page.locator('td', { hasText: '99' }).first()).toBeVisible()
    await page.getByPlaceholder('Why these changes belong together').fill('Restore the revenue series formula overwritten by a typed number.')
    await page.getByRole('button', { name: 'Propose group (not applied)' }).click()
    const g = page.getByTestId('correction-group').first()
    await expect(g).toContainText('proposed')
    await expect(g).toContainText('=H4*Inputs!$C$5/10')
    await g.locator('input.mono').fill('Summary!C5')
    await g.getByRole('button', { name: 'Preview impact' }).click()
    await expect(g).toContainText('preview only, nothing approved', { timeout: 120_000 })
    await shot(page, '08_correction_group_preview')
    await g.getByRole('button', { name: 'Approve whole group' }).click()
    await expect(g).toContainText('approved')
    await tab(page, 'Scenarios & goal seek')
    const cmp = page.getByTestId('compare-tool')
    await expect(cmp).toContainText('1 approved correction')
    await cmp.getByRole('button', { name: 'Compare' }).click()
    await expect(cmp.getByTestId('compare-result')).toContainText('Corrected', { timeout: 120_000 })
    await shot(page, '09_compare_original_corrected')
  })

  test('AI assistant reports unavailability without simulated answers', async ({ page }) => {
    await login(page, A); await page.goto(workbenchUrl)
    await page.getByRole('button', { name: 'Ask the assistant' }).click()
    await expect(page.getByTestId('ai-unavailable')).toContainText('No AI answers are simulated')
    await page.getByLabel('Question').fill('What is the equity IRR if the tariff is 2.50?')
    await page.getByRole('button', { name: 'Ask' }).click()
    await expect(page.getByRole('alert')).toContainText(/not configured|credential|unavailable/i)
    await expect(page.getByTestId('agent-answer')).toHaveCount(0)
    await shot(page, '10_assistant_unavailable')
  })

  test('another user cannot see the project or workbook', async ({ browser }) => {
    const ctx = await browser.newContext(); const page = await ctx.newPage()
    await register(page, B)
    await expect(page.getByText('E2E 150 MW solar bid')).toHaveCount(0)
    await page.goto(workbenchUrl)
    await expect(page.getByRole('alert')).toContainText(/not found/i)
    await page.goto(projectUrl)
    await expect(page.getByRole('alert')).toContainText(/not found/i)
    const status = await page.evaluate(async (u) => (await fetch(u.replace(/^.*\/projects\//, '/api/projects/').replace('/workbooks/', '/workbooks/') + '/semantic')).status, workbenchUrl)
    expect(status).toBe(404)
    await shot(page, '11_isolation_other_user')
    await ctx.close()
  })
})

async function login(page: Page, u: { email: string; password: string }) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(u.email); await page.getByLabel('Password').fill(u.password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Bid projects', exact: true })).toBeVisible()
}

// Supplied assessment workbook (git-ignored, optional). Screenshots stay in the ignored run dir: the file is not redistributable.
const SAMPLE = path.resolve(here, '..', '..', 'assessment-files', 'bid_model.xlsx')
test.describe('supplied workbook (if present)', () => {
  test.skip(!fs.existsSync(SAMPLE), 'assessment-files/bid_model.xlsx not present')
  test('analyse, map, and goal-seek the tariff for 14% equity IRR', async ({ page }) => {
    const out = path.join(here, '.run', 'sample-screenshots'); fs.mkdirSync(out, { recursive: true })
    await login(page, A)
    await page.goto('/projects/new'); await page.getByLabel('Project name').fill('Supplied model check')
    await page.getByRole('button', { name: 'Create project and add files' }).click(); await page.waitForURL(/\/files$/)
    await section(page, 'Documents')
    await page.locator('section.slot', { hasText: 'Financial model' }).locator('input[type=file]').setInputFiles(SAMPLE)
    await page.locator('section.slot', { hasText: 'Financial model' }).getByRole('link', { name: /Open financial model/ }).click()
    await page.getByRole('button', { name: 'Analyse workbook' }).click()
    await expect(page.getByText('structural defects')).toBeVisible({ timeout: 60_000 })
    await page.getByRole('button', { name: 'Recalculate baseline' }).click()
    await expect(page.locator('.banner', { hasText: /Recalculated/ })).toBeVisible({ timeout: 180_000 })
    await page.getByRole('button', { name: 'Identify model concepts' }).click()
    await expect(page.getByText('What this model is')).toBeVisible({ timeout: 60_000 })
    await page.screenshot({ path: path.join(out, 'sample_overview.png'), fullPage: true })
    await tab(page, 'Scenarios & goal seek')
    const gs = page.getByTestId('goal-seek-tool')
    await gs.locator('#gs-in').fill('Inputs!C12'); await gs.locator('#gs-out').fill('Returns!C8')
    await gs.getByLabel('Target').fill('0.14'); await gs.getByLabel('Lower bound').fill('2'); await gs.getByLabel('Upper bound').fill('5')
    await gs.getByRole('button', { name: 'Find value' }).click()
    await expect(gs.getByTestId('goal-seek-result')).toContainText(/Solution:|solutions found|not reachable|No solution/, { timeout: 300_000 })
    await page.screenshot({ path: path.join(out, 'sample_goal_seek.png'), fullPage: true })
    console.log('SAMPLE GOAL SEEK:', await gs.getByTestId('goal-seek-result').locator('.banner').innerText())
  })
})

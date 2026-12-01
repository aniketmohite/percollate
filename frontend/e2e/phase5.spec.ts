import { expect, test, type Page } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// Phase 5 browser workflow (brief §38, steps 1-17) against the real stack with the SUPPLIED files (git-ignored, read-only).
// Screenshots stay in the ignored run dir because they show supplied-file content.
const here = path.dirname(fileURLToPath(import.meta.url))
const ASSESS = path.resolve(here, '..', '..', 'assessment-files')
const SHOTS = path.join(here, '.run', 'phase5-screenshots')
const LIVE = process.env.PERCOLLATE_E2E_LIVE === '1'
const stamp = Date.now()
const A = { email: `bidder-a-${stamp}@example.com`, password: 'correct-horse-55' }
const B = { email: `bidder-b-${stamp}@example.com`, password: 'battery-staple-55' }
let projectUrl = ''

async function shot(page: Page, name: string) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true }) }
async function register(page: Page, u: typeof A) {
  await page.goto('/register'); await page.getByLabel('Email').fill(u.email); await page.getByLabel('Password').fill(u.password)
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('heading', { name: 'Bid projects', exact: true })).toBeVisible()
}
async function login(page: Page, u: typeof A) {
  await page.goto('/login'); await page.getByLabel('Email').fill(u.email); await page.getByLabel('Password').fill(u.password)
  await page.getByRole('button', { name: 'Sign in' }).click(); await expect(page.getByRole('heading', { name: 'Bid projects', exact: true })).toBeVisible()
}
const slot = (page: Page, title: string) => page.locator('section.slot').filter({ has: page.getByRole('heading', { name: title, exact: true }) })
/** Project workspace navigation rail (Phase 6C: one workspace replaces the separate model and bid workbenches). */
/** Detailed evidence views behind the bid journey (/projects/:id/details/:section), opened by URL. */
const DETAIL: Record<string, string> = { Tender: 'tender', 'Financial model': 'model', Market: 'market', 'Bid decision': 'simulation', Simulation: 'simulation', Documents: 'documents' }
async function section(page: Page, name: string) {
  const id = page.url().match(/\/projects\/([^/?#]+)/)![1]
  await page.goto(`/projects/${id}/details/${DETAIL[name]}`)
}

test.describe.serial('Phase 5 bid workflow', () => {
  test.skip(!fs.existsSync(path.join(ASSESS, 'tender.pdf')), 'assessment files not present')

  test('1-3: create project, upload the three inputs, analyse the financial workbook', async ({ page }) => {
    await register(page, A)
    await page.goto('/projects/new'); await page.getByLabel('Project name').fill('E2E 200 MW C&I solar bid')
    await page.getByRole('button', { name: 'Create project and add files' }).click(); await page.waitForURL(/\/files$/)
    projectUrl = page.url().replace(/\/files$/, '')
    await section(page, 'Documents')
    await slot(page, 'Financial model').locator('input[type=file]').setInputFiles(path.join(ASSESS, 'bid_model.xlsx'))
    await expect(slot(page, 'Financial model').getByText('bid_model.xlsx')).toBeVisible()
    await slot(page, 'Tender document').locator('input[type=file]').setInputFiles(path.join(ASSESS, 'tender.pdf'))
    await expect(slot(page, 'Tender document').getByText('tender.pdf')).toBeVisible()
    await slot(page, 'Auction history').locator('input[type=file]').setInputFiles(path.join(ASSESS, 'auction_history.xlsx'))
    await expect(slot(page, 'Auction history').getByText('auction_history.xlsx')).toBeVisible()
    await shot(page, '01_three_inputs_uploaded')
    await slot(page, 'Financial model').getByRole('link', { name: /Open financial model/ }).click()
    await page.getByRole('button', { name: 'Analyse workbook' }).click()
    await expect(page.getByText('structural defects')).toBeVisible({ timeout: 60_000 })
    await page.getByRole('button', { name: 'Recalculate baseline' }).click()
    await expect(page.locator('.banner', { hasText: /Recalculated/ })).toBeVisible({ timeout: 180_000 })
    await page.getByRole('button', { name: 'Identify model concepts' }).click()
    await expect(page.getByText('concepts identified')).toBeVisible({ timeout: 120_000 })
    await shot(page, '02_model_analysed')
  })

  test('4-6: analyse the tender, review requirements with sources, resolve interpretations', async ({ page }) => {
    await login(page, A); await page.goto(projectUrl + '/details/tender')
    await section(page, 'Tender')
    await page.getByLabel(/AI second pass/).setChecked(LIVE)
    await page.getByRole('button', { name: 'Analyse tender' }).click()
    const reqs = page.getByTestId('requirements')
    await expect(reqs).toBeVisible({ timeout: 240_000 })
    const emd = reqs.locator('tr[data-req="emd_per_mw"]')
    await expect(emd).toContainText('INR 8 lakh per MW'); await expect(emd).toContainText('quote verified')
    await expect(reqs.locator('tr[data-req="tariff_ceiling"]')).toContainText('not stated')
    await emd.getByRole('button', { name: /p\.21/ }).click()
    await expect(page.getByTestId('page-viewer')).toContainText('Earnest Money Deposit')
    await shot(page, '03_requirements_and_page_evidence')
    await expect(page.getByTestId('rules')).toContainText('needs decisions')
    const choose = async (id: string, text: RegExp) => {
      const box = page.getByTestId(`interp-${id}`)
      await box.getByRole('button', { name: text }).click()
      await expect(box.getByText('decided', { exact: true })).toBeVisible()
    }
    await choose('requirement:min_award_mw', /exactly 50 MW is allowed/)          // the conflicting "> 50 MW" vs "not less than 50 MW"
    await choose('price_band_rounding', /^Truncate/)
    await choose('partial_award_granularity', /multiples of the bid capacity step/)
    await choose('cuf_band_basis', /^Relative/)
    await choose('rule_absent:tariff_ceiling', /No tariff ceiling applies/)          // absence of a material rule is confirmed, never assumed
    await expect(page.getByTestId('rules')).toContainText('ready')
    await shot(page, '04_interpretations_resolved')
  })

  test('7-9: analyse auction data, review quality, decide the unit conversion, select comparables', async ({ page }) => {
    await login(page, A); await page.goto(projectUrl + '/bid?tab=market')
    await page.getByRole('button', { name: 'Analyse data' }).click()
    await expect(page.getByTestId('quality')).toBeVisible({ timeout: 60_000 })
    await expect(page.getByTestId('quality')).toContainText(/duplicate rows/i)
    await expect(page.getByTestId('comparables')).toContainText('Waiting for your decision')
    await shot(page, '05_market_quality_and_proposals')
    const paise = page.getByTestId('proposal-paise_to_inr:MOCK-2023-008')
    await paise.getByRole('button', { name: 'Accept' }).click()
    await expect(paise.getByText('accepted')).toBeVisible({ timeout: 60_000 })
    await expect(page.getByTestId('comparables')).toContainText('n = 13')
    await expect(page.getByTestId('comparables')).toContainText('synthetic')
    await expect(page.getByTestId('comparables')).toContainText('no C&I')
    await page.getByRole('button', { name: 'Show records' }).click()
    await page.getByTestId('records').getByLabel(/changed or flagged only/).check()
    await expect(page.getByTestId('records')).toContainText('→')
    await shot(page, '06_comparables_and_records')
  })

  test('10-11: run compliance validation and configure financial constraints', async ({ page }) => {
    await login(page, A); await page.goto(projectUrl + '/bid?tab=tender')
    const comp = page.getByTestId('compliance')
    await comp.getByLabel('Bid capacity (MW)').fill('200'); await comp.getByRole('button', { name: 'Check' }).click()
    await expect(comp).toContainText('INR 16.00 crore')                            // EMD 8,00,000/MW × 200 MW = 16 crore, sized by the application
    await expect(comp.locator('tr', { hasText: /net worth/i }).first()).toContainText('cannot check')   // net worth not provided -> unknown, never passed
    await shot(page, '07_compliance')
    await section(page, 'Bid decision')
    const st = page.getByTestId('bid-settings')
    await st.getByLabel('Bid capacity (MW)').fill('200'); await st.getByLabel('Target equity IRR (%)').fill('14')
    await st.getByText('Advanced decision policy').click()
    await st.getByLabel('Ties without time stamps').selectOption('lose')
    await st.getByLabel('Tariff grid from').fill('2.45'); await st.getByLabel('to', { exact: true }).fill('2.65')
    await st.getByRole('button', { name: 'Save settings' }).click()
    await expect(page.getByTestId('readiness')).toContainText('ready to simulate')
  })

  test('12-15: simulate, inspect allocations, review recommendation, investigate an alternative', async ({ page }) => {
    test.setTimeout(15 * 60_000)
    await login(page, A); await page.goto(projectUrl + '/details/simulation')
    await page.getByRole('button', { name: 'Run bid simulation' }).click()
    await expect(page.getByTestId('sim-progress')).toBeVisible()
    const rec = page.getByTestId('recommendation')
    await expect(rec).toBeVisible({ timeout: 10 * 60_000 })
    await expect(rec).toContainText('No bid')
    await expect(rec.getByTestId('disclosure')).toContainText('synthetic')
    await expect(page.getByTestId('frontier-table')).toContainText('7 of 13')
    await shot(page, '08_recommendation_and_frontier')
    const row = page.getByTestId('frontier-table').locator('tr', { hasText: '2.54' }).first()
    await row.getByRole('button', { name: 'Auctions' }).click()
    await page.getByRole('button', { name: 'Trace' }).first().click()
    await expect(page.getByTestId('trace')).toContainText('S_E')
    await shot(page, '09_replay_trace')
    await expect(page.getByTestId('levers')).toBeVisible()
    const st = page.getByTestId('bid-settings')
    await st.getByLabel('Target equity IRR (%)').fill('12.5'); await st.getByLabel(/Compare capacities/).fill('100, 300')
    await st.getByRole('button', { name: 'Save settings' }).click()
    await page.getByRole('button', { name: 'Run bid simulation' }).click()
    await expect(page.getByTestId('strategies')).toBeVisible({ timeout: 10 * 60_000 })
    await expect(page.getByTestId('strategies')).toContainText('300 MW')
    await shot(page, '10_alternative_strategies')
  })

  test('16: ask an AI question about the recommendation', async ({ page }) => {
    test.setTimeout(6 * 60_000)
    await login(page, A); await page.goto(projectUrl + '/bid?tab=assistant')
    if (!LIVE) {
      await expect(page.getByText(/AI assistant unavailable/)).toBeVisible()
      await shot(page, '11_assistant_unavailable_hermetic'); return
    }
    await page.getByLabel('Question').fill('Should we participate in this auction at our 12.5% target? Explain the recommendation with its evidence.')
    await page.getByRole('button', { name: 'Ask' }).click()
    const ans = page.getByTestId('agent-answer')
    await expect(ans).toBeVisible({ timeout: 5 * 60_000 })
    await expect(ans).toContainText(/of 13/)
    await expect(ans).not.toContainText(/\d+(\.\d+)?\s*% (chance|probability)/)
    await shot(page, '11_assistant_live_answer')
  })

  test('17: user isolation and safe failure states', async ({ browser }) => {
    const ctx = await browser.newContext(); const page = await ctx.newPage()
    await register(page, B)
    await page.goto(projectUrl + '/bid?tab=tender')
    await expect(page.getByRole('alert')).toContainText(/not found/i)
    await page.goto('/projects/new'); await page.getByLabel('Project name').fill('Empty project')
    await page.getByRole('button', { name: 'Create project and add files' }).click(); await page.waitForURL(/\/files$/)
    await section(page, 'Tender')
    await expect(page.getByText(/No tender uploaded/)).toBeVisible()
    await section(page, 'Bid decision')
    await expect(page.getByTestId('readiness')).toContainText(/Upload and analyse the tender/)
    await page.getByRole('button', { name: 'Run bid simulation' }).click()
    await expect(page.locator('.banner', { hasText: /Blocked/ })).toBeVisible()
    await shot(page, '12_isolation_and_blocked')
    await ctx.close()
  })
})

import { expect, test, type Page } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// The approved bid journey: create (name only) → Files (analysis starts on its own) → Review (only questions that change the
// recommendation) → Decision (capacity and target return only). Hermetic part: unfamiliar synthetic inputs. Supplied-file part:
// the 14% / 12.5% results, compared with the API (skipped when the assessment files are absent).
const here = path.dirname(fileURLToPath(import.meta.url))
const FX = path.join(here, '.run', 'p6a')
const ASSESS = path.resolve(here, '..', '..', 'assessment-files')
const stamp = Date.now()
const U = { email: `journey-${stamp}@example.com`, password: 'journey-e2e-pass' }
const INTERNAL = /\b(BID_RANGE|NO_BID|INTERPRETATION_REQUIRED|capacity_ac_mw|equity_irr|min_award_mw|price_band_rounding|tender_analysis|semantic_analysis)\b|Deterministic|Calculation engine/

async function create(page: Page, name: string) {
  await page.goto('/projects/new')
  await expect(page.locator('main input')).toHaveCount(1)                        // the project name only
  await page.getByLabel('Project name').fill(name)
  await page.getByRole('button', { name: 'Create project and add files' }).click()
  await page.waitForURL(/\/files$/)
  return page.url().replace(/\/files$/, '')
}
async function upload(page: Page, files: { tender: string; model: string; market: string }) {
  for (const [k, f] of Object.entries(files)) {
    await page.getByTestId(`file-${k}`).locator('input[type=file]').setInputFiles(f)
    await expect(page.getByTestId(`file-${k}`).getByText(path.basename(f))).toBeVisible()
  }
}

test.describe.serial('Bid journey', () => {
  test.beforeAll(() => {
    if (!fs.existsSync(path.join(FX, 'meta.json')))
      execFileSync('uv', ['run', 'python', '-m', 'tests.p6a.e2e_fixtures', FX], { cwd: path.resolve(here, '..', '..', 'backend'), stdio: 'inherit' })
  })

  test('unfamiliar files: analysis runs without analysis buttons; review is in plain language', async ({ page }) => {
    test.setTimeout(8 * 60_000)
    await page.goto('/register'); await page.getByLabel('Email').fill(U.email); await page.getByLabel('Password').fill(U.password)
    await page.getByRole('button', { name: 'Create account' }).click(); await expect(page.getByRole('heading', { name: 'Bid projects', exact: true })).toBeVisible()
    const url = await create(page, 'Journey: unfamiliar trio')
    await expect(page.getByTestId('processing')).toContainText('No files yet')
    await upload(page, { tender: path.join(FX, 'p6a_U7.pdf'), model: path.join(FX, 'p6a_V01.xlsx'), market: path.join(FX, 'p6a_M6.xlsx') })
    await expect(page.getByRole('button', { name: /analy[sz]e|identify concepts|recalculate baseline/i })).toHaveCount(0)
    await expect(page.getByTestId('processing')).toContainText(/All three files ready|Needs attention/, { timeout: 5 * 60_000 })
    const pid = url.split('/projects/')[1]
    const runs = await (await page.request.get(`/api/projects/${pid}/runs?summary=true`)).json()
    expect(new Set(runs.map((r: any) => r.type))).toEqual(new Set(['tender_analysis', 'workbook_analysis', 'baseline', 'semantic_analysis', 'market_analysis']))
    expect(Object.keys(runs[0]).sort()).toEqual(['created_at', 'error', 'id', 'source_id', 'status', 'type', 'updated_at'])
    await page.getByRole('navigation', { name: 'Bid journey' }).getByRole('link', { name: /Review/ }).click()
    await expect(page.getByRole('heading', { name: 'Here is what Percollate understood.' })).toBeVisible()
    for (const s of ['review-tender', 'review-model', 'review-market']) await expect(page.getByTestId(s)).toBeVisible()
    expect(await page.locator('main').innerText()).not.toMatch(INTERNAL)
    // legacy section URLs open the detailed views
    await page.goto(url + '/tender'); await expect(page).toHaveURL(/\/details\/tender$/)
    await page.goto(url + '/documents'); await expect(page).toHaveURL(/\/files$/)
  })

  test('supplied files: no bid at 14%, bid range at 12.5%, from the backend', async ({ page }) => {
    test.skip(!fs.existsSync(path.join(ASSESS, 'tender.pdf')), 'assessment files not present')
    test.setTimeout(12 * 60_000)
    await page.goto('/login'); await page.getByLabel('Email').fill(U.email); await page.getByLabel('Password').fill(U.password)
    await page.getByRole('button', { name: 'Sign in' }).click(); await expect(page.getByRole('heading', { name: 'Bid projects', exact: true })).toBeVisible()
    const url = await create(page, 'Journey: supplied files')
    const pid = url.split('/projects/')[1]
    await upload(page, { tender: path.join(ASSESS, 'tender.pdf'), model: path.join(ASSESS, 'bid_model.xlsx'), market: path.join(ASSESS, 'auction_history.xlsx') })
    await expect(page.getByTestId('processing')).toContainText('All three files ready', { timeout: 5 * 60_000 })
    await page.getByRole('link', { name: /Review what Percollate understood/ }).click()
    const ceiling = page.getByTestId('decision-tender:rule_absent:tariff_ceiling')
    await ceiling.getByRole('button', { name: /No ceiling: any tariff can be bid/ }).click()
    await expect(ceiling).toContainText('Your answer')
    const paise = page.locator('[data-testid^="decision-market:paise"]')
    await paise.getByRole('button', { name: /convert to rupees/i }).click()
    await expect(paise).toContainText('Your answer', { timeout: 60_000 })
    await page.getByTestId('replay-details').getByRole('button', { name: 'Use the recommended answers' }).click()
    await page.getByRole('link', { name: 'Continue to the bid decision' }).click({ timeout: 120_000 })
    await expect(page.locator('main input[type=number]')).toHaveCount(2)
    const result = page.getByTestId('result')
    for (const [target, outcome] of [['14', 'NO_BID'], ['12.5', 'BID_RANGE']]) {
      await page.getByLabel('Proposed capacity', { exact: true }).fill('200')
      await page.getByLabel('Minimum acceptable equity IRR', { exact: true }).fill(target)
      await page.getByRole('button', { name: /Calculate recommendation|Update recommendation/ }).click()
      await expect(page.getByRole('button', { name: 'Recalculate' })).toBeVisible({ timeout: 8 * 60_000 })
      const l = await (await page.request.get(`/api/projects/${pid}/bid/simulations/latest`)).json()
      const rec = l.results.recommendation; const be = l.results.continuous_breakeven.tariff
      expect(rec.outcome).toBe(outcome)
      await expect(result).toContainText(outcome === 'NO_BID' ? 'No bid' : 'Bid range')
      await expect(result).toContainText(`₹${be.toFixed(4)}/kWh`)
      await expect(result).toContainText(`₹${rec.evidence.competitive_ceiling.tariff.toFixed(2)}/kWh`)
      await expect(result).toContainText('not a probability of winning')
      if (outcome === 'BID_RANGE') await expect(result).toContainText(`₹${rec.range_low.toFixed(2)} – ₹${rec.range_high.toFixed(2)}`)
      expect(await page.locator('main').innerText()).not.toMatch(INTERNAL)
    }
  })
})

import { expect, test, type Page } from '@playwright/test'

// Phase 6B: security and reliability behaviour that a user sees in the browser.
//  * a crafted address that is remembered for "return after sign-in" cannot send the browser off the application;
//  * repeated failed sign-ins are throttled with a readable message (429), and a browser that signed in before keeps working;
//  * storage and limit errors are shown as plain messages (no stack traces, no internal detail).
const stamp = Date.now()
const U = { email: `p6b-${stamp}@example.com`, password: 'phase6b-browser-1' }

async function signIn(page: Page, email: string, password: string) {
  await page.goto('/login'); await page.getByLabel('Email').fill(email); await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
}

test.describe.serial('Phase 6B browser checks', () => {
  test('register (this browser becomes a known device)', async ({ page }) => {
    await page.goto('/register'); await page.getByLabel('Email').fill(U.email); await page.getByLabel('Password').fill(U.password)
    await page.getByRole('button', { name: /Create account|Register/ }).click()
    await expect(page.getByRole('heading', { name: 'Bid projects', exact: true })).toBeVisible()
    await page.context().storageState({ path: 'e2e/.run/p6b-known-device.json' })
  })

  test('a crafted return address cannot leave the application after sign-in', async ({ browser }) => {
    const ctx = await browser.newContext(); const page = await ctx.newPage()
    const base = String(test.info().project.use.baseURL).replace(/\/$/, '')
    // absolute in-app URLs only: a bare '//host' would be treated by the test runner itself as another site
    for (const crafted of ['/projects/%5C%5Cevil.example', '//evil.example/projects', '/%5Cevil.example']) {
      await page.goto(base + crafted)
      await expect(page).toHaveURL(/\/login$/)
      await page.getByLabel('Email').fill(U.email); await page.getByLabel('Password').fill(U.password)
      await page.getByRole('button', { name: 'Sign in' }).click()
      await expect(page.getByRole('heading', { name: 'Bid projects', exact: true })).toBeVisible()
      expect(new URL(page.url()).host).toBe(new URL(test.info().project.use.baseURL as string).host)
      expect(new URL(page.url()).pathname).toBe('/projects')
      await page.getByRole('button', { name: 'Account' }).click()
      await page.getByRole('button', { name: 'Sign out' }).click()
      await expect(page).toHaveURL(/\/login$/)
      await ctx.clearCookies()
    }
    await ctx.close()
  })

  test('failed sign-ins are throttled with a readable message; a known browser still signs in', async ({ browser }) => {
    const stranger = await (await browser.newContext()).newPage()
    for (let i = 0; i < 5; i++) {
      await signIn(stranger, U.email, `wrong-password-${i}`)
      await expect(stranger.getByRole('alert')).toContainText(/Incorrect email or password/)
    }
    await signIn(stranger, U.email, U.password)                      // even the right password is refused while locked
    await expect(stranger.getByRole('alert')).toContainText(/Too many failed sign-in attempts.*Try again in \d+ seconds/)
    await expect(stranger.getByRole('alert')).not.toContainText(/Traceback|Exception|sqlite/i)
    const known = await (await browser.newContext({ storageState: 'e2e/.run/p6b-known-device.json' })).newPage()
    await known.context().clearCookies({ name: 'percollate_session' })
    await signIn(known, U.email, U.password)
    await expect(known.getByRole('heading', { name: 'Bid projects', exact: true })).toBeVisible()
  })
})

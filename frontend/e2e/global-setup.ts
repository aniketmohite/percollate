import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))

/** Generate synthetic fixture workbooks (backend/tests/e2e_fixtures.py) and a clean screenshot directory. */
export default function globalSetup() {
  const run = path.join(here, '.run')
  fs.mkdirSync(run, { recursive: true })
  execFileSync('uv', ['run', 'python', '-m', 'tests.e2e_fixtures', path.join(run, 'fixtures')], { cwd: path.resolve(here, '..', '..', 'backend'), stdio: 'inherit' })
  fs.mkdirSync(path.resolve(here, '..', '..', 'docs', 'phase-4', 'screenshots'), { recursive: true })
}

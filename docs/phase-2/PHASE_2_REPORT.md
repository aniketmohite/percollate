# Phase 2 Report: Application Foundation, Authentication and User Isolation

**Status: complete.** All completion criteria were met and verified (§10). Awaiting approval. Phase 3 has not started; nothing is committed. No financial functionality exists yet, and the UI says so.

## 0. Phase 1 reporting correction (done first)

`spikes/phase-1/results/totals.json` sums to 379 for every engine. The closure summary had left out the "skipped: no independent reference" category (1 check per engine), and had mixed in a security-probe finding that sits outside the matrix.

Both are corrected in `docs/phase-1/CALC_ENGINE_COMPARISON.md` and `docs/phase-1/PHASE_1_REPORT.md`. Nothing needed re-running. The decision log records LibreOffice as the **approved** engine (D9), together with D18–D20.

## 1. Architecture implemented

A modular monolith with these modules:
- `backend/app/{api, auth, contracts, core, db, services, storage, workers, calc}`;
- `backend/migrations`;
- `frontend/src/{api, components, features/auth, pages, types}`.

There is one FastAPI process. Background runs go through a bounded slot pool, with one spawned child process per run. There are no queues, brokers or extra services.

## 2. Dependencies (pinned, locked)

- **Backend:** Python 3.12.11 via uv 0.8.2, locked in `backend/uv.lock`.
  - Runtime: `fastapi` 0.118.0, `uvicorn` 0.37.0, `sqlalchemy` 2.0.43, `alembic` 1.16.5, `pydantic` 2.11.9, `pydantic-settings` 2.11.0, `python-multipart` 0.0.20.
  - Dev only: `pytest` 8.4.2, `httpx` 0.28.1.
  - **Not included:** `formulas`, `openpyxl`, the prototype evaluator or anything else from `spikes/`.
  - Install time: 3 s, with uv's cache warm.
- **Frontend:** locked in `frontend/package-lock.json`, exact versions. Install time: 21 s.
  - Runtime: `react` 18.3.1, `react-dom` 18.3.1, `react-router-dom` 6.28.0.
  - Dev: `vite` 5.4.11, `@vitejs/plugin-react` 4.3.4, `typescript` 5.6.3, `@types/react` 18.3.12, `@types/react-dom` 18.3.1.
- **System:** LibreOffice (calculations only), already installed in Phase 1. Supported OS: macOS 13+ and Linux; Windows untested.

## 3. Database

The migration `0001_initial` creates exactly **`users`, `projects`, `runs`**, plus Alembic's own `alembic_version`.

| Table | Columns | Constraints and indexes |
|---|---|---|
| users | id (32-hex random), email (unique, normalised lower-case), password_hash, **session_version** (logout invalidation), created_at | `uq_users_email`, `ck_users_email_normalised` |
| projects | id, user_id (FK → users, cascade), name, status, file_manifest JSON, knowledge_base JSON, created_at, updated_at | `ix_projects_user_id`, `ck_projects_status` |
| runs | id, project_id (FK → projects, cascade), type, status, input_snapshot JSON (written once, never updated), results, execution_metadata, error, created_at, updated_at | `ix_runs_project_id`, `ix_runs_status`, `ck_runs_status` |

- **SQLite settings:** `foreign_keys=ON`, `journal_mode=WAL`, `busy_timeout=5000`, `synchronous=NORMAL`.
- **Schema ownership:** Alembic only; there is no `create_all`.
- **Verified on a fresh database:** upgrade and downgrade both work (scratch database plus every test's temporary database).

## 4. Authentication

- **Passwords:** stdlib scrypt (n=2¹⁴, r=8, p=1) with a unique 16-byte salt per password and a constant-time compare. A dummy verification runs for unknown emails, so login failures take similar time either way.
- **Session:** an HMAC-SHA256-signed token `{uid, sv, iat, exp}` in a cookie that is HttpOnly, SameSite=Lax, `Secure` configurable, and expires after 12 h.
  - **Signing secret:** taken from `PERCOLLATE_SECRET_KEY`, or generated once into `data/secret.key` (0600, git-ignored).
  - **Logout:** increments `session_version`, so replaying an old token fails (tested).
- **CSRF:** every POST, PATCH or DELETE must carry the `X-Percollate-CSRF: 1` header. A cross-site page can't add it without a CORS preflight, and we refuse those preflights. When the browser sends an `Origin`, it must be in the allow-list.
- **Responses:** password hashes never appear in responses (tested).

## 5. API endpoints (`/api`)

**Health:**
- `GET /health`
- `GET /readiness`: database and engine reported separately, with an overall `ready | degraded | unavailable`.

**Auth:**
- `POST /auth/register`
- `POST /auth/login`
- `POST /auth/logout`
- `GET /auth/me`

**Projects:**
- `POST /projects`
- `GET /projects`
- `GET /projects/{id}`
- `PATCH /projects/{id}`
- `DELETE /projects/{id}`: returns 409 while runs are in progress.

**Sources:**
- `POST /projects/{id}/sources`: multipart `category` plus `file`.
- `GET /projects/{id}/sources`
- `GET /projects/{id}/sources/{source_id}/download`

**Runs:**
- `POST /projects/{id}/runs`: only the registered `selftest` type; parameters are schema-validated and extra fields rejected.
- `GET /projects/{id}/runs`
- `GET /projects/{id}/runs/{run_id}`

**Errors:** all errors use the `{"error": ApiError}` envelope (code, plain-language message, request id) with no stack traces. Foreign or unknown ids return 404.

## 6. Frontend screens

- Login.
- Registration.
- Project list, with create, an empty state and loading states.
- Project detail:
  - three upload slots (financial model, tender document, auction history) showing active-version metadata, validation issues and calculation eligibility;
  - replace-with-new-version, with earlier versions listed;
  - rename and delete.

The header shows a calculation-engine status badge read from `/readiness`. Routes are protected, and the API client is typed. Error banners show the server's message and reference id. The layout is responsive.

An explicit notice says analysis is not built yet. **No fabricated numbers are shown.**

## 7. Upload and storage

**Storage layout:** `data/users/<user>/projects/<project>/sources/<random-id>.<fmt>`.
- Every path is built only from server-generated hex ids, and checked to stay inside the data directory.
- The original filename is kept as cleaned metadata only.

**Upload handling:**
- Files stream to a temporary `.incoming-*` file with a size cap, and are hashed with SHA-256 along the way.
- The real format is detected from the file's content, and rejected if the extension doesn't match or the category doesn't accept that format.
- The file is moved into place atomically, set to read-only (`0444`), and never overwritten.
- Rejected uploads leave no file behind.

**Checks by file type:**

| Type | Checks | Effect |
|---|---|---|
| XLSX | Entry count, total uncompressed size, compression ratio (zip-bomb guard), unsafe part names, required workbook parts, archive checksum test | Failure rejects the upload |
| XLSX | **Macros:** content type or a `vbaProject.bin` part | Stored, but marked **calculation-ineligible** |
| XLSX | **External links:** `externalLinks/` parts, external relationships, workbook-reference formulas | Stored, but marked **calculation-ineligible** |
| Encrypted | Office and PDF encryption | Rejected |
| PDF | Truncation, encryption, active content (noted only) | Truncated or encrypted: rejected |
| CSV | UTF-8 encoding, delimiter detection | Failure rejects the upload |

Nothing in an upload is executed or fetched.

**Replacement:** a new upload in an existing category becomes a new active version. Earlier versions are kept, marked superseded, and their bytes stay unchanged. The knowledge base records an invalidation entry. Earlier run snapshots keep the source id and hash they used (tested).

## 8. Background execution

`RunManager` runs jobs through a `ThreadPoolExecutor` with **2 slots** by default (`PERCOLLATE_CALC_WORKERS`). Each run gets:
- a spawned child process;
- a hard timeout (`PERCOLLATE_RUN_TIMEOUT_SECONDS`, default 120 s) that kills the process;
- a private temporary directory under `runs/<id>/tmp`, always removed afterwards.

**Status rules:**
- Transitions are validated: `pending → running → succeeded | partial | blocked | failed | cancelled`.
- A blocked result must list its blocking issues.
- Failures are recorded as structured errors.

**Restart behaviour:** on startup, runs left `pending` or `running` are marked `failed: RUN_INTERRUPTED`. On shutdown, in-flight runs finish (bounded by the timeout) and queued ones are cancelled.

**Job types:** only registered types can run. Phase 2 ships one deterministic `selftest` job.

**Phase 3:** the LibreOffice per-run profile and temporary-directory strategy is carried over in `app/calc/libreoffice.py`, which currently contains the startup canary.

## 9. Automated tests: `40 passed in 12.15s`

| File | Tests | Covers |
|---|---|---|
| `test_db.py` | 6 | Fresh migration creates exactly 3 tables; WAL, foreign-key and busy-timeout settings; indexes; unique and normalised email; FK enforcement (projects, runs); status check constraint; persistence and cascade; 8 threads × 10 concurrent short transactions |
| `test_auth.py` | 8 | Register, login, me, logout; replaying a token after logout; duplicate email (case-insensitive); identical message for wrong password and unknown user; validation; unauthenticated 401s; expired and tampered tokens; CSRF header and origin; scrypt salts |
| `test_isolation.py` | 4 | Two-user cross-access matrix (11 attack requests); impersonation through `user_id` in body or query; independent work by both users; per-user storage paths |
| `test_uploads.py` | 7 | Valid xlsx, pdf and csv; wrong extension, signature and category; empty, oversized and corrupt files; encrypted (synthetic and the real Phase 1 encrypted file); path-traversal filename; macros, external links (relationship and formula), traversal entry and zip bomb; replacement plus run-snapshot pinning plus original integrity plus no leftover temp files |
| `test_runs.py` | 7 | Success, failure, blocked; unregistered or extra-parameter job rejected; timeout kill; 5 simultaneous submissions with ≤ 2 running at once and results kept with their runs; run ownership; restart recovery; independent snapshots |
| `test_health_engine.py` | 5 | Health; readiness reports database and engine separately (degraded when the engine is off); a missing engine degrades with install instructions; the **real LibreOffice canary passes (6.0)**; the canary **detects** an engine set to trust saved values (999) |
| `test_contracts_v1.py` | 3 | All 16 v1.0 invariants, plus the v1.1 changes (acknowledgement never verifies) |

**Frontend:** `tsc -b` type-check passes, and the production build succeeds (175 KB JS, 57 KB gzipped).

**Browser-level automated tests:** not set up. Playwright isn't installed, and adding browsers would cost more setup time than the phase allows.

**Live smoke test instead:** both dev servers were started and the browser's API calls were scripted through the **Vite proxy origin** (`http://127.0.0.1:5173`), with a cookie jar, the anti-forgery header and an `Origin` header. Results:
- `index.html` was served;
- readiness reported `ready`, with the LibreOffice canary returning 6.0;
- register returned 201, and the cookie was HttpOnly;
- creating a project returned 201;
- all 3 uploads returned 201;
- a bad upload returned 422 `FILE_TYPE_MISMATCH`;
- the replacement became v2;
- a run was submitted (202), then succeeded with 3 pinned sources;
- logout returned 204, and the next `me` call returned 401.

**Not done:** nobody has clicked through the UI by hand. That should happen at your review.

## 10. Two-user isolation results

| Check | Result |
|---|---|
| User B reading, modifying, deleting, listing sources of, downloading from, uploading to, listing runs of, reading a run of, or submitting a run in user A's project | **404** in all cases, with no leak of A's name or hashes |
| B combining its own project id with A's source or run id | 404 |
| B sending A's `user_id` in the body | 422 (extra fields rejected) |
| B sending A's `user_id` in the query string | Ignored; returns B's own empty list |
| Storage | Each user's files sit only under their own `users/<id>/projects/<pid>/` tree |

## 11. Security verification

- No hardcoded secrets; the only secret-like string is the test-only key in the tests.
- `.env` is ignored; `.env.example` is tracked and contains no credentials.
- No sample-specific logic: a grep for sample sheet names, cells and tender ids in `backend/app` and `frontend/src` finds nothing.
- Authorization is enforced on the backend only.
- Filesystem paths never come from user input.
- Originals are read-only and their hashes verified.
- Macros and external links are never executed or followed.
- No subprocess uses a shell.
- The CORS allow-list is explicit, and the `nosniff` header is set.
- This is input validation, not an OS sandbox.

## 12. Original file integrity

- `assessment-files/` checksums: all 4 OK.
- Held-out seal: intact.
- The Phase 1 fixtures are untouched; `W13_encrypted.xlsx` is only read by a test.

## 13. Local startup

```bash
./setup.sh
cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000    # API → http://127.0.0.1:8000/api/health
cd frontend && npm run dev                                                # UI  → http://localhost:5173
cd backend && uv run pytest ; cd frontend && npm run build                # tests
```

## 14. Files created or modified

- **Created:**
  - `backend/` (app, migrations, tests, `pyproject.toml`, `uv.lock`, `alembic.ini`);
  - `frontend/` (src, `package.json`, `package-lock.json`, `vite.config.ts`, `tsconfig.json`, `index.html`);
  - `.env.example`, `setup.sh`;
  - `docs/phase-2/CONTRACT_CHANGES.md`, `docs/phase-2/PHASE_2_REPORT.md`.
- **Modified:**
  - `README.md` (setup instructions);
  - `docs/phase-0/DECISIONS.md` (D9, D18–D20 approved);
  - `docs/phase-0/IMPLEMENTATION_ROADMAP.md` (actual time);
  - `docs/phase-1/CALC_ENGINE_COMPARISON.md` and `docs/phase-1/PHASE_1_REPORT.md` (count correction).
- **Local only, git-ignored:** `.env`, plus `data/` holding the smoke-test database and uploads, the generated secret, the engine profile and dev logs.

## 15. Elapsed time

**Phase 2:** 23:44–00:01, **about 0:17**, against the 0:35 time-box.

**Running total:** about **1:29**. See `IMPLEMENTATION_ROADMAP.md` §1.

## 16. Limitations and blockers

- **Single API process:** upload manifest updates are serialised by an in-process per-project lock, so multiple uvicorn workers would need a database-level lock. This is documented.
- **No browser-automation tests:** the UI has not been exercised through clicks.
- **Duplicate registration** returns 409, which reveals that an account exists. I accepted this for a local tool.
- **Diagnostic job:** the `selftest` job is reachable through the API by any signed-in user, bounded by schema, worker slots and timeout. It can be disabled with `PERCOLLATE_ENABLE_DIAGNOSTIC_JOBS=false`.
- **No blockers.**

## 17. Decisions requiring approval

1. **Contract v1.1.0 changes** (CONTRACT_CHANGES.md): `unassessed` capability; the `acknowledged_unverified` rename plus `is_verified()`; 6 new error codes.
2. **Workbooks with macros or external links:** stored but calculation-ineligible, rather than rejected outright, so structural review stays possible.
3. **The extra `users.session_version` column**, used for real logout invalidation (no new table).
4. **The `selftest` diagnostic job** stays enabled by default for local use. Alternatively, disable it by default before submission.

# Contract changes in Phase 6B (v1.4.0 → v1.5.0)

All changes are additive. Existing clients keep working.

## New error codes

| Code | HTTP | Retry? | Meaning and user message |
|---|---|---|---|
| `STORAGE_UNAVAILABLE` | 503, with `Retry-After: 2` | Yes | The database is busy (another writer holds a lock beyond the 5 s busy timeout), or it is not initialised. Messages: "The database is temporarily busy. Nothing was saved; please retry in a moment." or "The database is not initialised. The administrator must run `uv run alembic upgrade head` …". Previously a bare 500 `INTERNAL`. |
| `STORAGE_FULL` | 507 | After space is freed | The disk is full: an upload or write failed with `ENOSPC` or `EDQUOT`. Nothing was stored, and partial uploads are removed. Previously a bare 500. |
| `RATE_LIMITED` | 429, with `Retry-After` | After the given seconds | Too many failed sign-ins for this account (see D80). |

## Changed behaviour of existing fields

- **Internal run failures.** `runs.error` no longer carries `detail`, which held the raw exception text, as the Phase 1 contract already required. The message now gives a reference (the first 12 characters of the run id). The diagnostic stays in the server log.
- **`LIMIT_EXCEEDED` as a run error.** It is also used when a run is stopped by the memory limit (`PERCOLLATE_RUN_MAX_MEMORY_MB`), not only as a blocker.
- **`execution_metadata.peak_rss_mb`.** Added to every calculation run: the peak resident memory of the run's process tree (job, LibreOffice and OCR).
- **`ENGINE_FAILURE` and `ENGINE_TIMEOUT` messages.** These are now plain sentences ("LibreOffice could not process the file: …"), without library warnings. Raw engine output is logged.
- **Results saved before success.** A calculation whose results could not be saved to the project knowledge base ends `failed`, with `STORAGE_UNAVAILABLE` or `INTERNAL`. It is no longer reported `succeeded`.
- **Page images.** `GET …/tender/pages/{page}/image` may return 422 `LIMIT_EXCEEDED` when a page cannot be rendered within the preview bounds. The analysis is unaffected.
- **Response headers.** All API responses carry `Cache-Control: no-store` (unless the endpoint sets its own), `X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`. CORS now lists `PUT`.
- **Device cookie.** `POST /api/auth/register` and `/api/auth/login` also set `percollate_device`, a signed, HttpOnly cookie scoped to `/api/auth` and valid for 180 days. It is used only for sign-in throttling and carries no identity.

Test: `tests/test_contracts_v1.py::test_v11_additions` asserts version 1.5.0 and the new codes.

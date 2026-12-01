# Contract changes: v1.0 → v1.1.0 (Phase 2)

The approved v1.0 contracts moved to `backend/app/contracts/models.py`. Their semantics and every v1.0 invariant are preserved: the original 16 checks still pass, in `backend/tests/test_contracts_v1.py`.

Four changes were required. Three are additive; one renames an enum value for clarity, and nothing had stored it yet.

| Change | Kind | Why | Test |
|---|---|---|---|
| `CapabilityLevel.unassessed` | additive | Uploads are validated at package level, but structural analysis (L1) hasn't run yet. Labelling an upload L1 would overstate it, and L0 would wrongly say "rejected" | `test_v11_additions`; upload tests assert `capability == 'unassessed'` |
| `Verification.user_acknowledged` renamed to **`acknowledged_unverified`**, plus a helper `is_verified()` that returns true **only** for `verified_against_cache` | rename (no stored data existed) | The brief requires that acknowledging a stale-cache discrepancy never promotes a result to verified. The new name and helper make that explicit for every consumer | `test_v11_acknowledgement_never_verifies` |
| `ErrorCode` additions: `INVALID_REQUEST`, `CSRF_REJECTED`, `RUN_INTERRUPTED`, `RUN_TIMEOUT`, `UNSUPPORTED_FORMAT`, `ENGINE_UNAVAILABLE` | additive | Needed by request validation, CSRF protection, run recovery and timeout, and format rejection | `test_v11_additions` plus API tests asserting these codes |
| `CONTRACT_VERSION = '1.1.0'` | version | Minor version bump for the additive changes | `test_v11_additions` |

**Storage wrapper, not a contract change:** the project `file_manifest` stores each upload as:

`{category, document: SourceDocument, version, active, calculation_eligible, superseded_at, superseded_by}`

`SourceDocument` itself is unchanged (`extra='forbid'` is kept).

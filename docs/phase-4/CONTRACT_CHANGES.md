# Contract changes: v1.1.0 → v1.2.0 (Phase 4)

`backend/app/contracts/models.py`. Every v1.0 and v1.1 invariant still holds (`backend/tests/test_contracts_v1.py`).

| Change | Kind | Why | Test |
|---|---|---|---|
| `ErrorCode.LLM_RATE_LIMITED` | additive | Provider 429s are retried with backoff; when retries are exhausted, the user gets a specific, plain-language error instead of a generic failure | `test_contracts_v1.py::test_v11_additions`; `test_agent.py::test_provider_rate_limit_retry_and_hard_failure` |
| `CONTRACT_VERSION = '1.2.0'` | version | Minor bump for the additive change | same |

**Used unchanged:** `AgentExecution` and `ToolCall` (schema 1.0) record each agent run; `CorrectionPatch` records every patch inside a correction group; `ValidationIssue` carries notes and methodology findings.

## Not contract changes (storage and API additions)

**Knowledge-base JSON** (in the `projects` table, so still three tables):
- `semantic`: concepts, decisions, sheet roles, note and methodology findings, AI review metadata.
- `correction_groups`: each group holds `CorrectionPatch` items plus preconditions.

**API:**
- New endpoints under `/api/projects/{id}/workbooks/{sid}/`: `semantic`, `semantic/concepts/{concept}`, `correction-groups`, `correction-groups/{gid}/decision`, `correction-groups/{gid}/preview`, `agent`.
- `GET /api/readiness` gained `ai_assistant` (availability only, never credentials).

# Contract changes: v1.2.0 → v1.3.0 (Phase 4 extension: provider-agnostic LLM layer)

| Change | Kind | Why | Test |
|---|---|---|---|
| `ErrorCode` additions: `LLM_MISSING_CREDENTIALS`, `LLM_AUTH_FAILED`, `LLM_MODEL_UNAVAILABLE`, `LLM_UNSUPPORTED_CAPABILITY`, `LLM_QUOTA_EXCEEDED`, `LLM_PROVIDER_ERROR`, `LLM_CONNECTION_FAILED`, `LLM_LOCAL_UNAVAILABLE`, `LLM_TIMEOUT`, `LLM_CONTEXT_LIMIT`, `LLM_REQUEST_REJECTED`, `LLM_ENDPOINT_BLOCKED`, `LLM_CANCELLED` | additive | Normalised, actionable provider errors regardless of the vendor | `test_llm_adapters.py::test_error_normalisation` (14 cases × 3 protocols) |
| `AgentExecution` schema `1.1`: adds `provider`, `cached_input_tokens`, `request_count`, `tool_call_count`, `usage_complete`, `pricing_source`; `input_tokens`, `output_tokens` and `estimated_cost_usd` become nullable | additive (1.0 records stay valid) | Usage and cost that a provider does not report, or that has no configured price, stay unknown instead of being estimated | `test_agent_providers.py::test_unknown_pricing_reports_unknown_cost` |
| `CONTRACT_VERSION = '1.3.0'` | version | Minor bump | `test_contracts_v1.py` |

**Unchanged:** `LLM_UNAVAILABLE` still means "no AI configured or AI disabled". An unconfigured assistant returns 503 with this code.

**Internal, provider-neutral types** (`app/llm/types.py`): `Message`, `ToolCall`, `ToolResult`, `ToolSpec`, `Usage`, `ChatRequest`, `ChatResponse`, `StreamEvent`, `Capabilities`. These replace the previous Anthropic-shaped content blocks inside the agent loop.

**Database:** unchanged (Alembic head `0001_initial`). A per-user settings column was prototyped, then removed before any commit, when AI configuration became server-side only (D49).

**API additions:**
- `POST /api/projects/{id}/runs/{run_id}/cancel` (agent runs only).

There is no AI settings API: provider, model and key are server configuration.

`GET /api/readiness`: `ai_assistant` now describes the server default for any provider.

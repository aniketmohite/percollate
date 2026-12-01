"""Normalised LLM errors. Every adapter maps provider-specific failures onto these codes with an actionable message.
Messages never contain credentials (see `redact`)."""
import re

# code -> default actionable message
MESSAGES = {
    'LLM_UNAVAILABLE': 'AI is not configured. Configure a provider in AI Settings; deterministic features keep working.',
    'LLM_MISSING_CREDENTIALS': 'This provider needs an API key. Add one in AI Settings (or set it on the server).',
    'LLM_AUTH_FAILED': 'The provider rejected the API key. Check or replace the key in AI Settings.',
    'LLM_MODEL_UNAVAILABLE': 'The selected model is not available for this key or endpoint. Choose another model.',
    'LLM_UNSUPPORTED_CAPABILITY': 'The selected model does not support a capability this feature needs.',
    'LLM_RATE_LIMITED': 'The provider is rate limiting requests. Try again shortly.',
    'LLM_QUOTA_EXCEEDED': 'The provider reports that the account quota or credit is exhausted.',
    'LLM_PROVIDER_ERROR': 'The provider returned a server error or is overloaded. Try again later.',
    'LLM_CONNECTION_FAILED': 'The provider endpoint could not be reached.',
    'LLM_LOCAL_UNAVAILABLE': 'The local model server is not running or not reachable at the configured address.',
    'LLM_TIMEOUT': 'The provider did not respond within the time limit.',
    'LLM_INVALID_OUTPUT': 'The model returned a response that could not be used.',
    'LLM_CONTEXT_LIMIT': "The request exceeded the model's context window.",
    'LLM_REQUEST_REJECTED': 'The provider rejected the request.',
    'LLM_BUDGET_EXCEEDED': 'The token or cost budget for this request was reached.',
    'LLM_ENDPOINT_BLOCKED': 'This endpoint address is not permitted by the server configuration.',
    'LLM_CANCELLED': 'The request was cancelled.',
}
RETRYABLE = {'LLM_RATE_LIMITED', 'LLM_PROVIDER_ERROR', 'LLM_TIMEOUT', 'LLM_CONNECTION_FAILED'}


class LLMError(Exception):
    def __init__(self, code: str, message: str | None = None, retryable: bool | None = None, retry_after: float | None = None,
                 provider: str | None = None, status: int | None = None):
        msg = message or MESSAGES.get(code, 'AI request failed.')
        super().__init__(msg)
        self.code, self.message = code, msg
        self.retryable = (code in RETRYABLE) if retryable is None else retryable
        self.retry_after, self.provider, self.status = retry_after, provider, status

    def to_dict(self) -> dict:
        return {'code': self.code, 'message': self.message, 'retryable': self.retryable, 'provider': self.provider, 'status': self.status}


_KEYLIKE = re.compile(r'\b(sk|pk|rk|gsk|xai|key|AIza)[-_A-Za-z0-9]{12,}\b')


def redact(text: str, secrets: tuple[str | None, ...] = ()) -> str:
    """Remove known secrets and key-shaped tokens from provider-supplied text before it is logged or shown."""
    out = str(text or '')
    for s in secrets:
        if s and len(s) >= 6:
            out = out.replace(s, '[redacted]')
            out = out.replace(s[:8], '[redacted]') if len(s) > 16 else out
    return _KEYLIKE.sub('[redacted]', out)[:500]

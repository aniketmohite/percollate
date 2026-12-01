"""Bounded retry for retryable provider errors (rate limits, overload, timeouts, transient connection failures). Never switches
provider or model: a fallback would send workbook data to a party the user did not choose.

One TOTAL deadline covers every attempt, including connection set-up, reading the response and the waits between attempts
(Phase 6B: three 15 s attempts plus backoff made one call last ~50 s). Each attempt gets only the time that is left; a retry,
or a wait, that cannot fit in the remaining time is not started."""
import dataclasses, time

from app.llm.errors import LLMError

MIN_ATTEMPT_S = 1.0


def call_with_retry(provider, req, attempts: int = 3, max_sleep: float = 20.0, total_s: float | None = None):
    base = req.timeout_s or getattr(getattr(provider, 'cfg', None), 'timeout_s', None) or 120.0
    deadline = time.monotonic() + (total_s if total_s is not None else 2 * base)
    last = None
    for i in range(attempts):
        left = deadline - time.monotonic()
        if left < MIN_ATTEMPT_S:
            break
        try:
            return provider.chat(dataclasses.replace(req, timeout_s=min(base, left)))
        except LLMError as e:
            last = e
            if not e.retryable or i == attempts - 1: raise
            if req.cancel is not None and req.cancel.is_set(): raise LLMError('LLM_CANCELLED')
            delay = min(e.retry_after if e.retry_after is not None else 2 ** i, max_sleep)
            if deadline - time.monotonic() < delay + MIN_ATTEMPT_S:
                raise                                                     # no time left for another attempt
            if req.cancel is not None:
                if req.cancel.wait(delay): raise LLMError('LLM_CANCELLED')
            else:
                time.sleep(delay)
    raise last if last is not None else LLMError('LLM_TIMEOUT', 'The AI provider did not answer within the time allowed.')

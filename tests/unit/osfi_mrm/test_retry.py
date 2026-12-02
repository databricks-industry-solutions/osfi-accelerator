import pytest
from mrm_agent.retry import is_retryable, with_retries


class Http(Exception):
    def __init__(self, status):
        super().__init__(f"status {status}")
        self.status_code = status


def test_retries_rate_limits_then_succeeds():
    calls, sleeps = [], []

    def flaky(messages):
        calls.append(1)
        if len(calls) < 3:
            raise Http(429)
        return "ok"

    assert with_retries(flaky, sleep=sleeps.append)([]) == "ok"
    assert len(calls) == 3 and len(sleeps) == 2 and sleeps[1] > 0


def test_does_not_retry_client_errors_and_gives_up_after_max():
    def bad(messages):
        raise Http(400)
    with pytest.raises(Http):
        with_retries(bad, sleep=lambda s: None)([])
    calls = []

    def always_busy(messages):
        calls.append(1)
        raise Http(503)
    with pytest.raises(Http):
        with_retries(always_busy, max_retries=2, sleep=lambda s: None)([])
    assert len(calls) == 3


def test_is_retryable_by_name():
    TooManyRequests = type("TooManyRequests", (Exception,), {})
    assert is_retryable(TooManyRequests()) and not is_retryable(ValueError("x"))

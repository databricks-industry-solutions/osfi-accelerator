import pytest
from credit_pd.monitor import create_monitor_tolerantly


def _raise(exc):
    def create():
        raise exc
    return create


def test_created():
    assert create_monitor_tolerantly(lambda: None, "t") == "created"


def test_existing_monitor_is_tolerated():
    assert create_monitor_tolerantly(_raise(RuntimeError("Monitor already exists")), "t") == "exists"


def test_quota_error_chained_under_sdk_timeout_is_tolerated(capsys):
    quota = RuntimeError("Cannot create Monitor because it exceeds the number of limit 1000.")
    timeout = TimeoutError("Timed out after 0:05:00")
    timeout.__cause__ = quota
    assert create_monitor_tolerantly(_raise(timeout), "pd_scored") == "quota"
    assert "pd_scored monitor not created" in capsys.readouterr().out


def test_other_errors_propagate():
    with pytest.raises(ValueError):
        create_monitor_tolerantly(_raise(ValueError("bad column")), "t")

"""MRM_DECISION_WRITER: one system records model sign-off per deployment.

When the FINS review app (team9) or a GRC import is the writer, the app refuses its own review
requests, decisions and condition-met writes before any check or write runs, and tells the UI so
it can hide the forms. The accelerator's own records (exemptions, remediation plans, board packs,
control attestations) are not affected.
"""

from __future__ import annotations

import dataclasses

import pytest
from mrm_app.settings import Settings, SettingsError

from tests.unit.app.fakes import SETTINGS, FakeExecutor, as_user, make_app

BASE = {"DATABRICKS_WAREHOUSE_ID": "wh", "MRM_CATALOG": "cat"}
MODEL_WRITES = ("/api/signoff/decisions", "/api/signoff/submissions",
                "/api/signoff/conditions/met")


def test_default_writer_is_the_accelerator():
    s = Settings.from_env(BASE)
    assert s.decision_writer == "accelerator" and s.records_decisions


@pytest.mark.parametrize("value", ["team9", "import"])
def test_other_writers_are_accepted(value):
    s = Settings.from_env({**BASE, "MRM_DECISION_WRITER": value})
    assert s.decision_writer == value and not s.records_decisions


def test_unknown_writer_fails_at_startup():
    with pytest.raises(SettingsError, match="MRM_DECISION_WRITER"):
        Settings.from_env({**BASE, "MRM_DECISION_WRITER": "both"})


@pytest.mark.parametrize("path", MODEL_WRITES)
@pytest.mark.parametrize("writer", ["team9", "import"])
def test_model_signoff_writes_are_refused_before_any_sql(path, writer):
    ex = FakeExecutor({})
    app = make_app(ex, settings=dataclasses.replace(SETTINGS, decision_writer=writer))
    r = app.test_client().post(path, json={"model_key": "cat.s.credit"},
                               headers=as_user("approver-one"))
    assert r.status_code == 403
    assert "not in this app" in r.get_json()["message"]
    assert ex.calls == []


def test_whoami_reports_the_writer():
    app = make_app(FakeExecutor({}), settings=dataclasses.replace(SETTINGS,
                                                                  decision_writer="team9"))
    r = app.test_client().get("/api/health/whoami", headers=as_user("someone"))
    assert r.get_json()["decision_writer"] == "team9"

from __future__ import annotations

import pytest

from osfi_mrm.appetite import limits as L
from osfi_mrm.appetite.run import alert_spec, parse_emails


def _f(key, **kw):
    base = {"model_key": key, "risk_tier": "tier_1", "origin": "internal", "served": False,
            "approved": True, "overdue": False, "breached": False, "residual_risk": "low",
            "open_condition_days": None, "high_findings": 0}
    return base | kw


FACTS = [
    _f("a", served=True, approved=False),                       # 4.1 breach
    _f("b", residual_risk="high"), _f("c", residual_risk="high"),
    _f("d", origin="vendor"),
    _f("e", risk_tier="tier_2", overdue=True),
]


def test_the_synthetic_sample_statement_is_valid_and_labelled():
    (a,) = L.default_appetites()
    assert "synthetic" in a.title.lower()
    assert {x.statement_ref for x in a.limits} == {f"4.{i}" for i in range(1, 8)}
    assert {x.mode for x in a.limits} == {"alert", "block"}


def test_count_share_and_status():
    (a,) = L.default_appetites()
    by = {x.id: x for x in a.limits}
    m = L.measure(by["tier1_unapproved_in_production"], FACTS)
    assert (m["actual"], m["status"], m["match_keys"]) == (1.0, "breach", ["a"])
    assert set(m["scope_keys"]) == {"a", "b", "c", "d"}
    m = L.measure(by["tier1_high_residual"], FACTS)
    assert (m["actual"], m["status"], m["headroom"]) == (2.0, "within", 0.0)
    m = L.measure(by["tier1_vendor_share"], FACTS)
    assert m["actual"] == pytest.approx(0.25) and m["status"] == "within"
    m = L.measure(by["overdue_reviews"], FACTS)
    assert m["status"] == "breach" and m["match_keys"] == ["e"]
    assert L.measure(by["tier1_vendor_share"], [])["status"] == "no_data"


def test_breach_keeps_the_time_it_started():
    apps = L.default_appetites()
    s1, scope = L.evaluate(apps, FACTS, {}, "2026-12-01T00:00:00+00:00")
    row = next(r for r in s1 if r["limit_id"] == "tier1_unapproved_in_production")
    assert row["breached_since"] == "2026-12-01T00:00:00+00:00" and row["mode"] == "block"
    prev = {r["limit_id"]: r for r in s1}
    s2, _ = L.evaluate(apps, FACTS, prev, "2026-12-02T00:00:00+00:00")
    row = next(r for r in s2 if r["limit_id"] == "tier1_unapproved_in_production")
    assert row["breached_since"] == "2026-12-01T00:00:00+00:00"
    ok = [r for r in s2 if r["status"] == "within"]
    assert all(r["breached_since"] is None for r in ok)
    assert {"limit_id": "tier1_unapproved_in_production", "model_key": "a", "matches": True} in scope


@pytest.mark.parametrize("raw,msg", [
    ({"id": "x1x", "title": "t", "statement_ref": "1", "measure": "sum", "operator": "lte",
      "threshold": 0}, "measure"),
    ({"id": "x1x", "title": "t", "statement_ref": "1", "measure": "count", "operator": "lte",
      "threshold": 0, "mode": "warn"}, "mode"),
    ({"id": "x1x", "title": "t", "statement_ref": "1", "measure": "share", "operator": "lte",
      "threshold": 0.5}, "scope"),
    ({"id": "x1x", "title": "t", "statement_ref": "1", "measure": "share", "operator": "lte",
      "threshold": 5, "scope": {"field": "served", "op": "truthy"}}, "fraction"),
    ({"id": "x1x", "title": "t", "statement_ref": "1", "measure": "count", "operator": "lte",
      "threshold": 0, "match": {"field": "not_a_fact", "op": "truthy"}}, "unknown field"),
])
def test_invalid_limits_are_rejected(raw, msg):
    with pytest.raises(L.AppetiteError, match=msg):
        L.parse_limit(raw)


def test_emails_and_alert_spec():
    assert parse_emails("no-reply@databricks.com; bugbounty@databricks.com,") == ["no-reply@databricks.com", "bugbounty@databricks.com"]
    with pytest.raises(ValueError):
        parse_emails("not an email")
    from osfi_mrm.config import Settings

    s = Settings("cat", "reg", "smp", (), "ep")
    a = alert_spec(s, "wh", ["no-reply@databricks.com"])
    assert "cat.reg.appetite_status" in a.query_text and "status = 'breach'" in a.query_text
    assert a.evaluation.notification.subscriptions[0].user_email == "no-reply@databricks.com"
    assert a.display_name.endswith("(cat.reg)")


def test_count_conditions_are_rejected_in_limits():
    raw = {"id": "x1x", "title": "t", "statement_ref": "1", "measure": "count", "operator": "lte",
           "threshold": 0, "match": {"count": "signoffs", "op": "gte", "value": 1}}
    with pytest.raises(L.AppetiteError, match="count"):
        L.parse_limit(raw)


def test_model_facts_approval_follows_the_gate():
    """approved / conditional use the same predicate as is_approved(): the latest approver row
    (fail closed) and an evidence hash equal to the current pack. So a later exempt or unknown
    decision, a missing or changed hash, or a review trigger is not counted approved, and
    reporting agrees with the gate. Scenarios in test_signoff_contract.py run the view itself."""
    from tests.unit.osfi_mrm.sqlite_registry import Registry

    h = "a" * 64
    reg = Registry()
    reg.model()
    reg.decision("condition", decided_at="2026-11-01 10:00:00")  # no evidence hash
    assert reg.facts()["signoff_state"] == "conditional"
    assert (reg.facts()["approved"], reg.facts()["conditional"]) == (0, 0)
    assert reg.is_approved() is False
    reg.pack(h)
    reg.decision("condition", decided_at="2026-11-02 10:00:00", evidence_hash=h)
    assert (reg.facts()["approved"], reg.facts()["conditional"]) == (1, 1)
    assert reg.is_approved() is True
    reg.decision("exempt", decided_at="2026-11-03 10:00:00")
    assert (reg.facts()["approved"], reg.facts()["conditional"]) == (0, 0)
    assert reg.facts()["signoff_state"] == "rejected" and reg.is_approved() is False



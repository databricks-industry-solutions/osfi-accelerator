import datetime as dt

import pytest

from osfi_mrm.rules.pack import (
    PackError,
    catalog_rows,
    default_packs,
    evaluate_packs,
    evidence_record,
    parse_pack,
    rule_errors,
)

E23_ANCHORS = {"1.1", "1.2", "1.3", "2.1", "2.2", "2.3", "3.1", "3.2", "3.3", "3.4", "3.5",
               "3.6", "Appendix 1"}
NOW = dt.datetime(2027, 6, 1, tzinfo=dt.UTC)


def _e23():
    return next(p for p in default_packs() if p.pack == "osfi_e23")


def test_e23_pack_uses_real_principle_numbers():
    pack = _e23()
    assert pack.guideline == "CA_OSFI_E-23_Model-Risk-Management_2027"
    assert {r.requirement for r in pack.rules} <= E23_ANCHORS


def test_e23_active_and_proposed_rules():
    pack = _e23()
    assert [r.dimension for r in pack.active()] == [
        "registration", "champion_alias", "ownership", "model_type", "data_lineage",
        "monitoring", "eval_evidence", "monitoring", "monitoring", "monitoring", "monitoring",
        "documentation", "champion_alias", "champion_alias", "champion_alias", "champion_alias",
        "champion_alias", "champion_alias"]
    # Eight evidence dimensions (the brief's "eight checks").
    assert len({r.dimension for r in pack.active()}) == 8
    assert {r.id for r in pack.rules if r.status == "proposed"} == {
        "e23.approval.current_version", "e23.approval.rejected"}


def _served(signoffs):
    inv = {"model_key": "c.s.m", "registered_model_name": "c.s.m", "champion_version": "2",
           "owner": "o", "model_type": "classifier", "endpoint_name": "ep",
           "model_version": "2", "registration_status": "registered"}
    rec = evidence_record(inv, [{"edge_type": "data"}], [{"source": "monitor_profile"}], signoffs)
    return {f["rule_id"] for f in evaluate_packs(rec, now=NOW, include_proposed=True)}


def test_proposed_rules_are_not_evaluated_by_default():
    inv = {"model_key": "k", "registered_model_name": "c.s.m", "champion_version": "1",
           "owner": "o", "model_type": "x", "endpoint_name": "ep", "model_version": "1"}
    rec = evidence_record(inv, [{"edge_type": "data"}], [{"source": "monitor_profile"}])
    assert evaluate_packs(rec, now=NOW) == []


@pytest.mark.parametrize("signoffs, expected", [
    ([], {"e23.approval.current_version"}),
    ([{"role": "reviewer", "decision": "approve", "model_version": "2"}],
     {"e23.approval.current_version"}),
    ([{"role": "approver", "decision": "approve", "model_version": "1"}],
     {"e23.approval.current_version"}),  # approval of an older version does not count
    ([{"role": "approver", "decision": "condition", "model_version": "2"}], set()),
    ([{"role": "approver", "decision": "reject", "model_version": "2"}],
     {"e23.approval.current_version", "e23.approval.rejected"}),
])
def test_signoff_rules(signoffs, expected):
    assert _served(signoffs) == expected


def _approver(decision, at, decision_id="d", **extra):
    return {"role": "approver", "decision": decision, "model_version": "2",
            "decided_at": at, "decision_id": decision_id, **extra}


BOTH = {"e23.approval.current_version", "e23.approval.rejected"}


@pytest.mark.parametrize("later", ["reject", "exempt", "remediate", "unknown", None])
def test_signoff_rules_use_the_latest_approver_row(later):
    """Contract 0.3 (3.1/3.4): a later approver row of any value other than approve/condition
    replaces an earlier approval, and is not approved (fails closed)."""
    rows = [_approver("approve", "2026-11-01T10:00:00", "d1"),
            _approver(later, "2026-11-02T10:00:00", "d2")]
    assert _served(rows) == BOTH
    assert _served(list(reversed(rows))) == BOTH  # row order in the table does not matter


def test_signoff_rules_a_later_approval_clears_an_earlier_rejection():
    assert _served([_approver("reject", "2026-11-01T10:00:00", "d1"),
                    _approver("condition", "2026-11-02T10:00:00", "d2")]) == set()


@pytest.mark.parametrize("ids, expected", [(("d1", "d2"), BOTH), (("d2", "d1"), set())])
def test_signoff_rules_break_a_decided_at_tie_on_decision_id(ids, expected):
    at = "2026-11-05T10:00:00"
    assert _served([_approver("approve", at, ids[0]), _approver("reject", at, ids[1])]) == expected


def test_signoff_rules_count_any_source_system_and_ignore_other_roles():
    rows = [_approver("approve", "2026-11-01T10:00:00", "d1"),
            _approver("reject", "2026-11-02T10:00:00", "d2", source_system="rs_review"),
            {"role": "security", "decision": "approve", "model_version": "2",
             "decided_at": "2026-11-03T10:00:00", "decision_id": "d3"},
            {"role": "committee", "decision": "approve", "model_version": "2",
             "decided_at": "2026-11-04T10:00:00", "decision_id": "d4"}]
    assert _served(rows) == BOTH
    assert _served([_approver("approve", "2026-11-01T10:00:00", "d1"),
                    {"role": "security", "decision": "reject", "model_version": "2",
                     "decided_at": "2026-11-02T10:00:00", "decision_id": "d2"}]) == set()


def test_approval_state_matches_the_view_vocabulary():
    from osfi_mrm.rules.evidence import approval_state

    assert approval_state([], "2") == "pending"
    assert approval_state([_approver(None, None)], "2") == "rejected"
    assert approval_state([_approver("condition", "2026-11-01T10:00:00")], "2") == "conditional"
    assert approval_state([_approver("approve", "2026-11-01T10:00:00")], "3") == "pending"


def test_catalog_rows_cover_every_rule():
    rows = catalog_rows()
    assert len(rows) == sum(len(p.rules) for p in default_packs())
    assert all(r["severities"] and r["guideline"] for r in rows)


GOOD = {"id": "x.rule.one", "title": "t", "dimension": "dim", "requirement": "1",
        "when": {"field": "owner", "op": "is_null"},
        "outcomes": [{"severity": "info", "message": "m", "detail": "owner={owner!r}"}]}


@pytest.mark.parametrize("change, fragment", [
    ({"id": "Bad Id"}, "id must match"),
    ({"status": "live"}, "status"),
    ({"outcomes": [{"severity": "critical", "message": "m", "detail": "d"}]}, "severity"),
    ({"outcomes": [{"severity": "info", "message": "{owner.__class__}", "detail": "d"}]},
     "unknown template field"),
    ({"outcomes": [{"severity": "info", "message": "{owner:>99999}", "detail": "d"}]},
     "only {field}"),
    ({"outcomes": [{"severity": "info", "message": "{edges}", "detail": "d"}]},
     "unknown template field"),
    ({"outcomes": [{"when": {"field": "owner", "op": "is_null"}, "severity": "info",
                    "message": "m", "detail": "d"}]}, "last outcome"),
    ({"script": "import os"}, "unknown keys"),
])
def test_rule_errors(change, fragment):
    errs = rule_errors({**GOOD, **change})
    assert any(fragment in e for e in errs), errs


def test_good_rule_is_valid_and_duplicate_ids_rejected():
    assert rule_errors(GOOD) == []
    with pytest.raises(PackError, match="duplicate"):
        parse_pack({"pack": "p", "version": "1", "guideline": "g", "title": "t",
                    "rules": [GOOD, GOOD]})



def _rec(**details):
    inv = {"model_key": "c.s.m", "registered_model_name": "c.s.m", "champion_version": "2",
           "owner": "o", "model_type": "classifier", "endpoint_name": "ep",
           "model_version": "2", "registration_status": "registered", "details": details}
    rec = evidence_record(inv, [{"edge_type": "data"}], [{"source": "monitor_profile"}], [])
    return {f["rule_id"]: f["severity"] for f in evaluate_packs(rec, now=NOW)}


def test_breach_thresholds_contingency_and_decommission_rules():
    got = _rec(risk_tier="tier_1", alert_count=0)
    assert got["e23.monitoring.thresholds"] == "warn"
    assert got["e23.monitoring.contingency"] == "warn"
    got = _rec(risk_tier="tier_3", alert_count=0)
    assert got["e23.monitoring.thresholds"] == "info"
    assert "e23.monitoring.contingency" not in got
    got = _rec(risk_tier="tier_1", alert_count=1, breached_alerts=["auc drop"], fallback="v1")
    assert got["e23.monitoring.breach"] == "high"
    assert "e23.monitoring.thresholds" not in got and "e23.monitoring.contingency" not in got
    got = _rec(status="decommissioned", alert_count=0)
    assert got["e23.decommission.still_served"] == "high"
    assert "e23.monitoring.thresholds" not in got



def test_documentation_and_deployment_rules():
    got = _rec(risk_tier="tier_1", alert_count=1, fallback="v1",
               missing_documentation=["notebook"], has_deployment_job=False)
    assert got["e23.development.documentation"] == "high"
    assert got["e23.deployment.change_control"] == "warn"
    got = _rec(risk_tier="tier_2", alert_count=1, missing_documentation=[],
               has_deployment_job=True, deployment_job_id="123", deployment_state="failed")
    assert "e23.development.documentation" not in got
    assert "e23.deployment.change_control" not in got
    assert got["e23.deployment.job_failed"] == "high"



def test_security_rules():
    got = _rec(risk_tier="tier_1", alert_count=1, fallback="v", has_deployment_job=True,
               inference_logging=False, guardrails=False, broad_access=True,
               external_provider="openai")
    assert got["e23.deployment.inference_logging"] == "warn"
    assert got["e23.deployment.guardrails"] == "warn"
    assert got["e23.deployment.broad_access"] == "warn"
    assert got["e23.deployment.security_attestation"] == "warn"
    got = _rec(risk_tier="tier_3", alert_count=1, inference_logging=True, guardrails=False)
    assert "e23.deployment.guardrails" not in got  # not GenAI
    assert "e23.deployment.security_attestation" not in got

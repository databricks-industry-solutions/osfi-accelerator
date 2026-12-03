"""The sign-off write path: validation, separation of duties, append-only insert."""

from __future__ import annotations

import datetime as dt
import json

import pytest
from mrm_app import signoff

from tests.unit.app.fakes import OBO, FakeExecutor, make_app

TODAY = dt.date(2026, 12, 2)
INV = [{"model_key": "cat.s.credit", "model_version": "3", "owner": "dev-one",
        "details": '{"risk_tier":"tier_1","developer":"builder-one"}'}]
FINDINGS = [{"severity": "warn", "dimension": "monitoring", "rule_id": "e23.monitoring.snapshots"}]
PACKS = [{"pack": "osfi_e23", "pack_version": "1.0.0"}]
REVIEW = {"role": "reviewer", "model_version": "3", "decision": "approve",
          "decided_by": "reviewer-one"}


def body(**over):
    b = {"model_key": "cat.s.credit", "model_version": "3", "role": "reviewer",
         "decision": "approve", "rationale": "Evidence complete for intended use."}
    b.update(over)
    return b


def approval(**over):
    b = {"role": "approver", "approved_uses": ["Retail credit adjudication"],
         "next_review_date": "2027-12-01", "residual_risk": "medium"}
    b.update(over)
    return body(**b)


def responses(me="reviewer-one", history=None, inv=INV):
    return {"MODEL_INVENTORY": inv, "WHOAMI": [{"user": me}],
            "MODEL_SIGNOFFS": history if history is not None else [],
            "MODEL_FINDINGS": FINDINGS, "RULE_PACK_VERSIONS": PACKS, "INSERT_SIGNOFF": []}


def post(payload, resp):
    ex = FakeExecutor(resp)
    c = make_app(ex).test_client()
    return c.post("/api/signoff/decisions", json=payload, headers=OBO), ex


def inserted(ex):
    rows = [p for n, p in ex.calls if n == "INSERT_SIGNOFF"]
    return rows[0] if rows else None


# --- validation (pure) ----------------------------------------------------------------------

@pytest.mark.parametrize("over,msg", [
    ({"role": "owner"}, "role"),
    ({"decision": "maybe"}, "decision"),
    ({"rationale": "  "}, "rationale"),
    ({"decision": "condition"}, "mitigant"),
    ({"residual_risk": "extreme"}, "residual_risk"),
    ({"next_review_date": "2026-12-01"}, "future"),
    ({"next_review_date": "soon"}, "YYYY-MM-DD"),
    ({"evidence_pack_uri": "s3://bucket/x"}, "evidence_pack_uri"),
    ({"conditions": ["x" * 501], "decision": "condition"}, "at most"),
])
def test_validate_rejects(over, msg):
    with pytest.raises(signoff.SignoffError, match=msg):
        signoff.validate(body(**over), TODAY)


def test_approval_needs_uses_and_review_date():
    with pytest.raises(signoff.SignoffError, match="approved uses"):
        signoff.validate(body(role="approver"), TODAY)
    with pytest.raises(signoff.SignoffError, match="next review date"):
        signoff.validate(body(role="approver", approved_uses=["x"]), TODAY)
    assert signoff.validate(body(role="approver", decision="reject"), TODAY)["decision"] == "reject"


def test_lists_accept_newline_text():
    d = signoff.validate(body(decision="condition", conditions="Monthly drift check\n\nCap at $50k"),
                         TODAY)
    assert d["conditions"] == ["Monthly drift check", "Cap at $50k"]


# --- the endpoint ---------------------------------------------------------------------------

def test_reviewer_decision_is_inserted_as_the_user():
    r, ex = post(body(), responses())
    assert r.status_code == 201, r.get_json()
    out = r.get_json()
    assert out["decided_by"] == "reviewer-one" and out["role"] == "reviewer"
    row = inserted(ex)
    assert row["decision_id"] == out["decision_id"]
    assert json.loads(row["findings_snapshot"]) == FINDINGS
    assert row["rule_pack_version"] == "osfi_e23@1.0.0"
    assert row["catalog"] == "cat" and row["schema"] == "reg"
    assert "decided_by" not in row  # comes from current_user() in SQL, never the request


def test_owner_cannot_review_own_model():
    r, ex = post(body(), responses(me="DEV-ONE"))
    assert r.status_code == 403 and "owner" in r.get_json()["message"]
    assert inserted(ex) is None


def test_approval_needs_a_prior_review():
    r, ex = post(approval(), responses(me="approver-one"))
    assert r.status_code == 409 and inserted(ex) is None
    r, _ = post(approval(), responses(me="approver-one",
                                      history=[{**REVIEW, "decision": "reject"}]))
    assert r.status_code == 409


def test_reviewer_cannot_also_approve():
    r, ex = post(approval(), responses(me="reviewer-one", history=[REVIEW]))
    assert r.status_code == 403 and "reviewer" in r.get_json()["message"]
    assert inserted(ex) is None


def test_approval_defaults_risk_rating_to_the_risk_tier():
    r, ex = post(approval(), responses(me="approver-one", history=[REVIEW]))
    assert r.status_code == 201, r.get_json()
    row = inserted(ex)
    assert row["risk_rating"] == "tier_1" and row["next_review_date"] == "2027-12-01"
    assert json.loads(row["approved_uses"]) == ["Retail credit adjudication"]


def test_reject_needs_no_prior_review():
    r, ex = post(body(role="approver", decision="reject"), responses(me="approver-one"))
    assert r.status_code == 201 and inserted(ex)["decision"] == "reject"


def test_stale_version_is_a_conflict():
    r, ex = post(body(model_version="2"), responses())
    assert r.status_code == 409 and inserted(ex) is None


def test_unknown_model_is_404():
    r, _ = post(body(), responses(inv=[]))
    assert r.status_code == 404


def test_insert_is_append_only_sql():
    from mrm_app import queries

    sql = queries.INSERT_SIGNOFF.upper()
    assert sql.lstrip().startswith("INSERT INTO") and "CURRENT_USER()" in sql
    for verb in ("UPDATE ", "DELETE ", "MERGE "):
        assert verb not in sql
    for name, stmt in queries.ALL.items():
        if name == "MARK_CONDITION_MET":
            # The contract's one allowed change: a condition marked met, once.
            assert "AND MET_AT IS NULL" in stmt.upper() and "CURRENT_USER()" in stmt.upper()
            continue
        if not name.startswith("INSERT_"):
            assert not stmt.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "MERGE"))


def test_requires_token():
    ex = FakeExecutor(responses())
    r = make_app(ex).test_client().post("/api/signoff/decisions", json=body())
    assert r.status_code == 401 and ex.calls == []


def test_approval_needs_residual_risk():
    with pytest.raises(signoff.SignoffError, match="residual"):
        signoff.validate(body(role="approver", approved_uses=["x"], next_review_date="2027-12-01"),
                         TODAY)


def test_condition_accepts_a_justification_instead_of_mitigants():
    d = signoff.validate(body(decision="condition", justification="Stakeholders accept the gap."),
                         TODAY)
    assert d["conditions"] == [] and d["justification"]


def test_developer_cannot_review_or_approve():
    r, ex = post(body(), responses(me="Builder-One"))
    assert r.status_code == 403 and "developer" in r.get_json()["message"]
    r, _ = post(approval(), responses(me="builder-one", history=[REVIEW]))
    assert r.status_code == 403
    assert inserted(ex) is None


def test_residual_risk_and_justification_are_stored():
    r, ex = post(approval(decision="condition", conditions=["Quarterly backtest"],
                          condition_owner="owner-one", condition_due_date="2027-06-30",
                          justification="Known limitation on thin-file applicants."),
                 responses(me="approver-one", history=[REVIEW]))
    assert r.status_code == 201, r.get_json()
    row = inserted(ex)
    assert row["residual_risk"] == "medium" and row["justification"].startswith("Known")


def test_versionless_external_model_can_be_reviewed():
    inv = [{"model_key": "cat.ext.vendor", "model_version": None, "owner": "biz-owner",
            "details": '{"origin":"vendor"}'}]
    payload = body(model_key="cat.ext.vendor")
    payload.pop("model_version")
    r, ex = post(payload, responses(inv=inv))
    assert r.status_code == 201, r.get_json()
    assert inserted(ex)["model_version"] is None



def test_tier_policy_enforces_group_and_review_interval():
    pol = [{"tier": "tier_1", "review_interval_days": 365, "approver_group": "mrm-committee",
            "reviewer_group": None}]
    resp = responses(me="approver-one", history=[REVIEW])
    resp["TIER_POLICY"] = pol
    resp["IS_GROUP_MEMBER"] = [{"member": False}]
    r, ex = post(approval(), resp)
    assert r.status_code == 403 and "mrm-committee" in r.get_json()["message"]
    assert inserted(ex) is None
    resp["IS_GROUP_MEMBER"] = [{"member": True}]
    r, ex = post(approval(next_review_date="2029-01-01"), resp)
    assert r.status_code == 400 and "365 days" in r.get_json()["message"]
    r, ex = post(approval(next_review_date="2027-06-01"), resp)
    assert r.status_code == 201, r.get_json()
    assert [p["group_name"] for n, p in ex.calls if n == "IS_GROUP_MEMBER"] == ["mrm-committee"]


def test_decommissioned_model_cannot_be_approved():
    inv = [{**INV[0], "details": '{"status":"decommissioned","developer":"builder-one"}'}]
    r, ex = post(approval(), responses(me="approver-one", history=[REVIEW], inv=inv))
    assert r.status_code == 409 and inserted(ex) is None


def _exempt(me="approver-one", item=None, policy=None, member=True):
    resp = {"COVERAGE_ITEM": [item] if item else [], "WHOAMI": [{"user": me}],
            "TIER_POLICY": policy or [], "IS_GROUP_MEMBER": [{"member": member}],
            "INSERT_EXEMPTION": []}
    ex = FakeExecutor(resp)
    c = make_app(ex).test_client()
    r = c.post("/api/signoff/exemptions", json={"model_name": "cat.s.toy", "rationale": "Toy model."},
               headers=OBO)
    return r, [p for n, p in ex.calls if n == "INSERT_EXEMPTION"]


def test_exemption_is_recorded_for_a_coverage_item():
    r, ins = _exempt(item={"model_name": "cat.s.toy", "owner": "dev-one", "reason": "outside_scope"})
    assert r.status_code == 201 and r.get_json()["decision"] == "exempt"
    assert ins[0]["model_name"] == "cat.s.toy" and "outside_scope" in ins[0]["reason"]


def test_exemption_rules():
    item = {"model_name": "cat.s.toy", "owner": "dev-one", "reason": "outside_scope"}
    r, ins = _exempt(item=None)
    assert r.status_code == 404 and not ins
    r, ins = _exempt(me="dev-one", item=item)
    assert r.status_code == 403 and not ins
    r, ins = _exempt(item=item, policy=[{"tier": "negligible", "approver_group": "mrm-committee"}],
                     member=False)
    assert r.status_code == 403 and "mrm-committee" in r.get_json()["message"] and not ins


def test_breached_blocking_limit_refuses_approvals_in_scope():
    resp = responses(me="approver-one", history=[REVIEW])
    resp["APPETITE_BLOCKS"] = [{"limit_id": "tier1_high_residual", "title": "Tier 1 high residual",
                                "statement_ref": "4.3"}]
    r, ex = post(approval(), resp)
    assert r.status_code == 409 and "4.3" in r.get_json()["message"] and inserted(ex) is None
    r, ex = post(approval(decision="reject"), resp)  # a rejection is never blocked
    assert r.status_code == 201


def _remediate(limit_rows, payload=None):
    resp = {"APPETITE_LIMIT": limit_rows, "WHOAMI": [{"user": "cro-one"}], "INSERT_REMEDIATION": []}
    ex = FakeExecutor(resp)
    c = make_app(ex).test_client()
    body = payload or {"limit_id": "tier1_high_residual", "plan": "Re-validate two models by Q2.",
                       "due_date": "2027-06-30"}
    r = c.post("/api/appetite/remediations", json=body, headers=OBO)
    return r, [p for n, p in ex.calls if n == "INSERT_REMEDIATION"]


def test_remediation_is_recorded_only_for_a_breached_limit():
    r, ins = _remediate([{"limit_id": "tier1_high_residual", "status": "breach"}])
    assert r.status_code == 201 and ins[0]["due_date"] == "2027-06-30"
    r, ins = _remediate([{"limit_id": "tier1_high_residual", "status": "within"}])
    assert r.status_code == 409 and not ins
    r, ins = _remediate([])
    assert r.status_code == 404 and not ins
    r, ins = _remediate([{"status": "breach"}], {"limit_id": "x", "plan": "p", "due_date": "2020-01-01"})
    assert r.status_code == 400 and not ins


def test_block_applies_to_approvers_only():
    resp = responses(me="reviewer-one")
    resp["APPETITE_BLOCKS"] = [{"limit_id": "x", "title": "t", "statement_ref": "4.1"}]
    r, _ = post(body(), resp)  # a reviewer recommendation is not blocked
    assert r.status_code == 201


def test_remediation_needs_the_group_and_a_user():
    row = {"limit_id": "tier1_high_residual", "status": "breach", "committee_group": "brc"}
    resp = {"APPETITE_LIMIT": [row], "WHOAMI": [{"user": "cro-one"}],
            "IS_GROUP_MEMBER": [{"member": False}], "INSERT_REMEDIATION": []}
    ex = FakeExecutor(resp)
    c = make_app(ex).test_client()
    body_ = {"limit_id": "tier1_high_residual", "plan": "p", "due_date": "2027-06-30"}
    r = c.post("/api/appetite/remediations", json=body_, headers=OBO)
    assert r.status_code == 403 and "brc" in r.get_json()["message"]
    resp["WHOAMI"] = [{}]
    r = make_app(FakeExecutor(resp)).test_client().post("/api/appetite/remediations", json=body_,
                                                         headers=OBO)
    assert r.status_code == 403
    r = c.post("/api/appetite/remediations", json={**body_, "due_date": "2020-01-01"}, headers=OBO)
    assert "due_date" in r.get_json()["message"]


def test_board_report_approval():
    resp = {"WHOAMI": [{"user": "chair-one"}], "COMMITTEE_GROUP": [{"committee_group": "brc"}],
            "IS_GROUP_MEMBER": [{"member": True}], "INSERT_BOARD_REPORT": []}
    ex = FakeExecutor(resp)
    c = make_app(ex).test_client()
    body_ = {"period": "2026-Q4", "uri": "https://drive.example/pack", "summary": "Within appetite."}
    r = c.post("/api/appetite/board-reports", json=body_, headers=OBO)
    assert r.status_code == 201 and r.get_json()["period"] == "2026-Q4"
    ins = next(p for n, p in ex.calls if n == "INSERT_BOARD_REPORT")
    assert ins["uri"] == "https://drive.example/pack"
    resp["IS_GROUP_MEMBER"] = [{"member": False}]
    r = make_app(FakeExecutor(resp)).test_client().post("/api/appetite/board-reports", json=body_,
                                                         headers=OBO)
    assert r.status_code == 403
    r = c.post("/api/appetite/board-reports", json={**body_, "uri": "ftp://x"}, headers=OBO)
    assert r.status_code == 400


def test_security_attestation_block_and_role():
    inv = [{**INV[0], "endpoint_name": "ep"}]
    pol = [{"tier": "tier_1", "review_interval_days": 365, "security_attestation": "block"}]
    resp = responses(me="approver-one", history=[REVIEW], inv=inv)
    resp["TIER_POLICY"] = pol
    r, ex = post(approval(), resp)
    assert r.status_code == 409 and "security attestation" in r.get_json()["message"]
    sec = {"role": "security", "model_version": "3", "decision": "approve", "decided_by": "sec-one"}
    resp = responses(me="approver-one", history=[sec, REVIEW], inv=inv)
    resp["TIER_POLICY"] = pol
    r, ex = post(approval(), resp)
    assert r.status_code == 201, r.get_json()
    r, ex = post(body(role="security"), responses(me="sec-one", inv=inv))
    assert r.status_code == 201 and inserted(ex)["role"] == "security"


# --- sign-off data contract v0.1 (docs/signoff.md) ----------------------------------------------

HASH_A, HASH_B = "a" * 64, "b" * 64


def test_approver_conditions_need_an_owner_and_a_due_date():
    with pytest.raises(signoff.SignoffError, match="owner and a due date"):
        signoff.validate(approval(decision="condition", conditions=["Quarterly backtest"]), TODAY)
    d = signoff.validate(approval(decision="condition", conditions=[
        {"description": "Quarterly backtest", "owner": "owner-one", "due_date": "2027-03-31"}]),
        TODAY)
    assert d["condition_rows"][0]["owner"] == "owner-one"
    # A reviewer's recommended conditions stay text: only the approver's decision binds.
    assert signoff.validate(body(decision="condition", conditions=["x"]), TODAY)["conditions"]


def test_condition_rows_are_written_with_the_decision():
    r, ex = post(approval(decision="condition", conditions=["Quarterly backtest", "Cap at 5%"],
                          condition_owner="owner-one", condition_due_date="2027-03-31"),
                 responses(me="approver-one", history=[REVIEW]))
    assert r.status_code == 201, r.get_json()
    decision = inserted(ex)
    rows = json.loads(next(p for n, p in ex.calls if n == "INSERT_CONDITIONS")["rows"])
    assert [c["description"] for c in rows] == ["Quarterly backtest", "Cap at 5%"]
    assert {c["decision_id"] for c in rows} == {decision["decision_id"]}
    assert all(c["owner"] == "owner-one" and c["due_date"] == "2027-03-31" for c in rows)
    assert json.loads(decision["conditions"]) == ["Quarterly backtest", "Cap at 5%"]


def test_decision_carries_the_current_evidence_hash():
    resp = responses(me="approver-one", history=[REVIEW])
    resp["EVIDENCE_PACK"] = [{"evidence_hash": HASH_A, "evidence_format": "rs.evidence.pack/1",
                              "evidence_pack_uri": "/Volumes/c/s/v/pack.json"}]
    r, ex = post(approval(evidence_hash=HASH_A), resp)
    assert r.status_code == 201, r.get_json()
    row = inserted(ex)
    assert row["evidence_hash"] == HASH_A and row["evidence_format"] == "rs.evidence.pack/1"
    assert row["evidence_pack_uri"] == "/Volumes/c/s/v/pack.json"


def test_decision_on_changed_evidence_is_refused():
    resp = responses(me="approver-one", history=[REVIEW])
    resp["EVIDENCE_PACK"] = [{"evidence_hash": HASH_B}]
    r, ex = post(approval(evidence_hash=HASH_A), resp)
    assert r.status_code == 409 and "evidence pack" in r.get_json()["message"]
    assert inserted(ex) is None


def test_submitter_cannot_decide():
    r, ex = post(body(submitted_by="reviewer-one"), responses())
    assert r.status_code == 403 and "submitted" in r.get_json()["message"]
    assert inserted(ex) is None


def test_writer_identity_is_current_user():
    from mrm_app import queries

    for name in ("INSERT_SIGNOFF", "INSERT_EXEMPTION", "INSERT_REMEDIATION", "INSERT_BOARD_REPORT"):
        sql = getattr(queries, name)
        assert "'current_user', 'mrm_app'" in sql and "current_user()" in sql, name


def _met(payload, item, me="checker-one"):
    ex = FakeExecutor({"CONDITION_ITEM": [item], "WHOAMI": [{"user": me}],
                       "MARK_CONDITION_MET": []})
    c = make_app(ex).test_client()
    return c.post("/api/signoff/conditions/met", json=payload, headers=OBO), ex


ITEM = {"condition_id": "c1", "owner": "owner-one", "met_at": None, "model_key": "cat.s.credit",
        "model_owner": "dev-one", "developer": "builder-one"}


def test_condition_is_marked_met_once_by_someone_independent():
    r, ex = _met({"condition_id": "c1", "met_note": "Backtest Q1 attached."}, ITEM)
    assert r.status_code == 201 and r.get_json()["met_by"] == "checker-one"
    assert any(n == "MARK_CONDITION_MET" for n, _ in ex.calls)
    for me in ("owner-one", "dev-one", "builder-one"):
        r, ex = _met({"condition_id": "c1", "met_note": "done"}, ITEM, me=me)
        assert r.status_code == 403 and not any(n == "MARK_CONDITION_MET" for n, _ in ex.calls)
    r, _ = _met({"condition_id": "c1", "met_note": "again"}, {**ITEM, "met_at": "2027-01-01"})
    assert r.status_code == 409
    r, _ = _met({"condition_id": "c1"}, ITEM)
    assert r.status_code == 400

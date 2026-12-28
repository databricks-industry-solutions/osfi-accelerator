"""The sign-off write path: validation, separation of duties as the caller, and an append-only
insert by the app's service principal attributed to the verified proxy identity."""

from __future__ import annotations

import datetime as dt
import json

import pytest
from mrm_app import signoff

from tests.unit.app.fakes import APP_SP, TOKEN, FakeExecutor, as_user, make_app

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


SUBMISSION = [{"submission_id": "s-1", "submitted_by": "dev-one",
               "submitted_at": "2026-11-20T09:00:00Z"}]  # the model owner requested review


def responses(me="reviewer-one", history=None, inv=INV, submission=SUBMISSION):
    return {"MODEL_INVENTORY": inv, "WHOAMI": [{"user": me}], "LATEST_SUBMISSION": submission,
            "MODEL_SIGNOFFS": history if history is not None else [],
            "MODEL_FINDINGS": FINDINGS, "RULE_PACK_VERSIONS": PACKS, "INSERT_SIGNOFF": []}


def _whoami(resp) -> str:
    return ((resp.get("WHOAMI") or [{}])[0].get("user")) or "nobody"


def post(payload, resp, headers=None):
    """POST a decision as the user WHOAMI answers with (their token and proxy header)."""
    ex = FakeExecutor(resp)
    c = make_app(ex).test_client()
    return c.post("/api/signoff/decisions", json=payload,
                  headers=headers or as_user(_whoami(resp))), ex


def inserted(ex):
    """The decision the app's service principal inserted (never the caller's executor)."""
    assert not any(n.startswith(("INSERT_", "MARK_")) for n, _ in ex.reads)
    rows = [p for n, p in ex.writes if n == "INSERT_SIGNOFF"]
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
    assert row["decided_by"] == "reviewer-one" and row["identity_source"] == "app_proxy_header"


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
    assert sql.lstrip().startswith("INSERT INTO") and ":DECIDED_BY" in sql
    for verb in ("UPDATE ", "DELETE ", "MERGE "):
        assert verb not in sql
    for name, stmt in queries.ALL.items():
        assert not stmt.lstrip().upper().startswith(("UPDATE", "DELETE", "MERGE")), name
        if name == "MARK_CONDITION_MET":
            # Marking a condition met appends a row; the condition row itself never changes.
            assert stmt.lstrip().startswith(
                "INSERT INTO IDENTIFIER(:catalog || '.' || :schema || '.signoff_conditions_met')")
            assert ":met_by" in stmt and "NOT EXISTS" in stmt.upper()
            continue
        if not name.startswith("INSERT_"):
            assert not stmt.lstrip().upper().startswith("INSERT"), name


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
               headers=as_user(me))
    return r, [p for n, p in ex.writes if n == "INSERT_EXEMPTION"]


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
    r = c.post("/api/appetite/remediations", json=body, headers=as_user("cro-one"))
    return r, [p for n, p in ex.writes if n == "INSERT_REMEDIATION"]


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
    r = c.post("/api/appetite/remediations", json=body_, headers=as_user("cro-one"))
    assert r.status_code == 403 and "brc" in r.get_json()["message"]
    resp["WHOAMI"] = [{}]
    r = make_app(FakeExecutor(resp)).test_client().post("/api/appetite/remediations", json=body_,
                                                         headers=as_user("cro-one"))
    assert r.status_code == 403
    resp["WHOAMI"] = [{"user": "cro-one"}]
    r = c.post("/api/appetite/remediations", json={**body_, "due_date": "2020-01-01"},
               headers=as_user("cro-one"))
    assert "due_date" in r.get_json()["message"]


def test_board_report_approval():
    resp = {"WHOAMI": [{"user": "chair-one"}], "COMMITTEE_GROUP": [{"committee_group": "brc"}],
            "IS_GROUP_MEMBER": [{"member": True}], "INSERT_BOARD_REPORT": []}
    ex = FakeExecutor(resp)
    c = make_app(ex).test_client()
    body_ = {"period": "2026-Q4", "uri": "https://drive.example/pack", "summary": "Within appetite."}
    chair = as_user("chair-one")
    r = c.post("/api/appetite/board-reports", json=body_, headers=chair)
    assert r.status_code == 201 and r.get_json()["period"] == "2026-Q4"
    ins = next(p for n, p in ex.writes if n == "INSERT_BOARD_REPORT")
    assert ins["uri"] == "https://drive.example/pack" and ins["decided_by"] == "chair-one"
    resp["IS_GROUP_MEMBER"] = [{"member": False}]
    r = make_app(FakeExecutor(resp)).test_client().post("/api/appetite/board-reports", json=body_,
                                                         headers=chair)
    assert r.status_code == 403
    r = c.post("/api/appetite/board-reports", json={**body_, "uri": "ftp://x"}, headers=chair)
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


# --- sign-off data contract 0.3 (docs/signoff.md) ----------------------------------------------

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
    rows = json.loads(next(p for n, p in ex.writes if n == "INSERT_CONDITIONS")["rows"])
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
    resp = responses(submission=[{**SUBMISSION[0], "submitted_by": "Reviewer-One"}])
    r, ex = post(body(), resp)
    assert r.status_code == 403 and "submitted" in r.get_json()["message"]
    assert inserted(ex) is None


def test_write_statements_take_attribution_as_parameters():
    from mrm_app import queries

    for name in ("INSERT_SIGNOFF", "INSERT_EXEMPTION", "INSERT_REMEDIATION", "INSERT_BOARD_REPORT"):
        sql = getattr(queries, name)
        assert ":decided_by" in sql and ":identity_source, 'mrm_app'" in sql, name
        assert "current_user()" not in sql, name  # the writer is the app, not the person


def _met(payload, item, me="checker-one"):
    ex = FakeExecutor({"CONDITION_ITEM": item if callable(item) else [item], "WHOAMI": [{"user": me}],
                       "MARK_CONDITION_MET": [{"num_affected_rows": 1}]})
    c = make_app(ex).test_client()
    return c.post("/api/signoff/conditions/met", json=payload, headers=as_user(me)), ex


ITEM = {"condition_id": "c1", "owner": "owner-one", "met_at": None, "model_key": "cat.s.credit",
        "model_owner": "dev-one", "developer": "builder-one"}


def test_condition_is_marked_met_once_by_someone_independent():
    r, ex = _met({"condition_id": "c1", "met_note": "Backtest Q1 attached."}, ITEM)
    assert r.status_code == 201 and r.get_json()["met_by"] == "checker-one"
    (met,) = [p for n, p in ex.writes if n == "MARK_CONDITION_MET"]
    assert met["met_by"] == "checker-one" and met["condition_id"] == "c1"
    for me in ("owner-one", "dev-one", "builder-one"):
        r, ex = _met({"condition_id": "c1", "met_note": "done"}, ITEM, me=me)
        assert r.status_code == 403 and not any(n == "MARK_CONDITION_MET" for n, _ in ex.calls)
    r, _ = _met({"condition_id": "c1", "met_note": "again"}, {**ITEM, "met_at": "2027-01-01"})
    assert r.status_code == 409
    r, _ = _met({"condition_id": "c1"}, ITEM)
    assert r.status_code == 400


def test_a_concurrent_mark_met_that_lands_second_is_refused():
    """Two appends can both land on the warehouse; readers keep the first, and so does the API."""
    seen = []

    def item(params):
        seen.append(params)
        if len(seen) == 1:
            return [ITEM]  # the check: still unmet
        return [{**ITEM, "met_at": "2027-01-01T00:00:00", "met_op_id": "other-request"}]

    r, ex = _met({"condition_id": "c1", "met_note": "Attached."}, item)
    assert r.status_code == 409 and "already marked met" in r.get_json()["message"]
    assert [n for n, _ in ex.writes] == ["MARK_CONDITION_MET"]


# --- rule 6: one point of modification (contract 0.3) ----------------------------------------
# Checks run as the caller; the write runs with the app's service principal; decided_by is the
# proxy identity, verified against current_user() on the caller's token.

WRITES = ("INSERT_SIGNOFF", "INSERT_CONDITIONS", "INSERT_EXEMPTION", "INSERT_REMEDIATION",
          "INSERT_BOARD_REPORT", "MARK_CONDITION_MET")
_COVERAGE = {"model_name": "cat.s.toy", "owner": "dev-one", "reason": "outside_scope"}
_ENDPOINTS = [
    ("/api/signoff/decisions",
     approval(decision="condition", conditions=["Quarterly backtest"], condition_owner="owner-one",
              condition_due_date="2027-03-31"),
     {**responses(me="approver-one", history=[REVIEW])}, "INSERT_SIGNOFF", "decided_by"),
    ("/api/signoff/conditions/met", {"condition_id": "c1", "met_note": "Attached."},
     {"CONDITION_ITEM": [ITEM], "WHOAMI": [{"user": "approver-one"}],
      "MARK_CONDITION_MET": [{"num_affected_rows": 1}]}, "MARK_CONDITION_MET",
     "met_by"),
    ("/api/signoff/exemptions", {"model_name": "cat.s.toy", "rationale": "Toy model."},
     {"COVERAGE_ITEM": [_COVERAGE], "WHOAMI": [{"user": "approver-one"}]}, "INSERT_EXEMPTION",
     "decided_by"),
    ("/api/appetite/remediations",
     {"limit_id": "tier1_high_residual", "plan": "Re-validate by Q2.", "due_date": "2027-06-30"},
     {"APPETITE_LIMIT": [{"limit_id": "tier1_high_residual", "status": "breach"}],
      "WHOAMI": [{"user": "approver-one"}]}, "INSERT_REMEDIATION", "decided_by"),
    ("/api/appetite/board-reports",
     {"period": "2026-Q4", "uri": "https://drive.example/pack", "summary": "Within appetite."},
     {"WHOAMI": [{"user": "approver-one"}]}, "INSERT_BOARD_REPORT", "decided_by"),
]
_IDS = [e[0] for e in _ENDPOINTS]


def _call(path, payload, resp, headers, writer=None, settings=None):
    ex = FakeExecutor(resp)
    kwargs = {"settings": settings} if settings else {}
    app = make_app(ex, writer=writer, **kwargs)
    return app.test_client().post(path, json=payload, headers=headers), ex, app


@pytest.mark.parametrize("path, payload, resp, write, who", _ENDPOINTS, ids=_IDS)
def test_writes_use_the_app_principal_and_checks_use_the_caller(path, payload, resp, write, who):
    writer = FakeExecutor(resp)
    r, ex, app = _call(path, payload, resp, as_user("Approver-One"), writer=writer)
    assert r.status_code == 201, r.get_json()
    # Every check (current_user, inventory, history, groups) ran on the caller's executor ...
    assert ex.calls and not any(n in WRITES for n, _ in ex.calls)
    assert ("WHOAMI", {}) in ex.calls
    # ... and only the write ran on the app's, attributed to the proxy identity.
    assert [n for n, _ in writer.calls] and all(n in WRITES for n, _ in writer.calls)
    (row,) = [p for n, p in writer.calls if n == write]
    assert row[who] == "Approver-One"
    if write != "MARK_CONDITION_MET":
        assert row["identity_source"] == "app_proxy_header"
    seen = app.config["SEEN_TOKENS"]
    assert seen[0] == TOKEN and APP_SP in seen  # the caller's client first, the app's to write


@pytest.mark.parametrize("path, payload, resp, write, who", _ENDPOINTS, ids=_IDS)
def test_a_mismatched_proxy_identity_is_refused(path, payload, resp, write, who):
    r, ex, app = _call(path, payload, resp, as_user("someone-else"))
    assert r.status_code == 403 and "proxy identity" in r.get_json()["message"]
    assert ex.writes == [] and APP_SP not in app.config["SEEN_TOKENS"]


@pytest.mark.parametrize("path, payload, resp, write, who", _ENDPOINTS, ids=_IDS)
def test_a_missing_proxy_identity_is_refused(path, payload, resp, write, who):
    r, ex, app = _call(path, payload, resp, {"X-Forwarded-Access-Token": TOKEN})
    assert r.status_code == 401 and ex.writes == []
    assert APP_SP not in app.config["SEEN_TOKENS"]
    r, ex, _ = _call(path, payload, resp, {"X-Forwarded-Email": "approver-one"})  # no token
    assert r.status_code == 401 and ex.calls == []


def test_a_failed_check_never_builds_the_app_client():
    r, ex, app = _call("/api/signoff/decisions", body(), responses(me="dev-one"),
                       as_user("dev-one"))
    assert r.status_code == 403 and "owner" in r.get_json()["message"]
    assert ex.writes == [] and APP_SP not in app.config["SEEN_TOKENS"]


def test_decided_by_comes_from_the_proxy_header_not_the_body():
    payload = body(decided_by="mallory", identity_source="current_user", source_system="x",
                   decided_at="2020-01-01T00:00:00Z", met_by="mallory")
    r, ex = post(payload, responses())
    assert r.status_code == 201, r.get_json()
    row = inserted(ex)
    assert row["decided_by"] == "reviewer-one" and row["identity_source"] == "app_proxy_header"
    assert "source_system" not in row and "decided_at" not in row and "met_by" not in row
    r, ex = _met({"condition_id": "c1", "met_note": "n", "met_by": "mallory"}, ITEM)
    assert next(p for n, p in ex.writes if n == "MARK_CONDITION_MET")["met_by"] == "checker-one"


def test_the_user_header_is_the_fallback_proxy_identity():
    headers = {"X-Forwarded-Access-Token": TOKEN, "X-Forwarded-User": "reviewer-one"}
    r, ex = post(body(), responses(), headers=headers)
    assert r.status_code == 201 and inserted(ex)["decided_by"] == "reviewer-one"


def test_local_dev_ambient_credentials_still_write():
    """MRM_LOCAL_DEV=1 off-platform: no proxy and no token, so reads and the write both use the
    ambient credentials, and decided_by is that identity's current_user()."""
    from mrm_app.settings import Settings

    local = Settings(catalog="cat", schema="reg", warehouse_id="wh", local_dev=True)
    r, ex, _ = _call("/api/signoff/decisions", body(), responses(), {}, settings=local)
    assert r.status_code == 201, r.get_json()
    row = inserted(ex)
    assert row["decided_by"] == "reviewer-one" and row["identity_source"] == "current_user"
    # A proxy header, when present, must still match.
    r, ex, _ = _call("/api/signoff/decisions", body(), responses(),
                     {"X-Forwarded-Email": "someone-else"}, settings=local)
    assert r.status_code == 403 and ex.writes == []


# --- review follow-ups ---------------------------------------------------------------------

@pytest.fixture
def apps_runtime(monkeypatch):
    """The process looks like a deployed Databricks App."""
    monkeypatch.setenv("DATABRICKS_APP_NAME", "mrm-registry-dev")
    monkeypatch.setenv("DATABRICKS_APP_PORT", "8000")


def test_local_dev_is_refused_in_the_databricks_apps_runtime(apps_runtime, monkeypatch):
    import importlib
    import sys

    from mrm_app import create_app
    from mrm_app.settings import Settings, SettingsError

    with pytest.raises(SettingsError, match="MRM_LOCAL_DEV"):
        Settings.from_env({"DATABRICKS_WAREHOUSE_ID": "wh", "MRM_CATALOG": "cat",
                           "MRM_LOCAL_DEV": "1", "DATABRICKS_APP_PORT": "8000"})
    # Explicit settings: the factory refuses to build the app.
    local = Settings(catalog="cat", schema="reg", warehouse_id="wh", local_dev=True)
    with pytest.raises(SettingsError, match="MRM_LOCAL_DEV"):
        create_app(settings=local)
    # Lazy settings (gunicorn's mrm_app.wsgi calls create_app() with none): also refused.
    monkeypatch.setenv("MRM_LOCAL_DEV", "1")
    with pytest.raises(SettingsError, match="MRM_LOCAL_DEV"):
        create_app()
    monkeypatch.delitem(sys.modules, "mrm_app.wsgi", raising=False)
    with pytest.raises(SettingsError, match="MRM_LOCAL_DEV"):
        importlib.import_module("mrm_app.wsgi")
    monkeypatch.delitem(sys.modules, "mrm_app.wsgi", raising=False)


def test_the_per_request_guard_still_refuses_local_dev_in_the_apps_runtime(monkeypatch):
    """Second line: an app built off-platform with local_dev=True that then finds itself in the
    Apps runtime refuses a request without a token (401), with no client built."""
    from mrm_app.settings import Settings

    for marker in ("DATABRICKS_APP_NAME", "DATABRICKS_APP_PORT"):
        monkeypatch.delenv(marker, raising=False)
    local = Settings(catalog="cat", schema="reg", warehouse_id="wh", local_dev=True)
    ex = FakeExecutor(responses())
    app = make_app(ex, settings=local)
    monkeypatch.setenv("DATABRICKS_APP_PORT", "8000")
    r = app.test_client().post("/api/signoff/decisions", json=body(), headers={})
    assert r.status_code == 401 and ex.calls == [] and app.config["SEEN_TOKENS"] == []
    r = app.test_client().post("/api/signoff/decisions", json=body(),
                               headers={"X-Forwarded-Email": "reviewer-one"})
    assert r.status_code == 401 and ex.calls == []
    assert app.test_client().get("/api/health/whoami").get_json()["auth_mode"] == "none"


def test_local_dev_starts_off_platform_on_both_factory_paths(monkeypatch):
    from mrm_app import create_app
    from mrm_app.settings import Settings

    for marker in ("DATABRICKS_APP_NAME", "DATABRICKS_APP_PORT"):
        monkeypatch.delenv(marker, raising=False)
    monkeypatch.setenv("MRM_LOCAL_DEV", "1")
    assert create_app() is not None
    assert create_app(settings=Settings("cat", "reg", "wh", local_dev=True)) is not None


def test_local_dev_settings_are_accepted_off_platform(monkeypatch):
    from mrm_app.settings import Settings

    for marker in ("DATABRICKS_APP_NAME", "DATABRICKS_APP_PORT"):
        monkeypatch.delenv(marker, raising=False)
    s = Settings.from_env({"DATABRICKS_WAREHOUSE_ID": "wh", "MRM_CATALOG": "cat",
                           "MRM_LOCAL_DEV": "1"})
    assert s.local_dev


class _FailingWriter:
    """The app's writer, failing on one statement (a warehouse error mid-request)."""

    def __init__(self, fail_on):
        self.fail_on, self.calls = fail_on, []

    def run(self, statement, params):
        from mrm_app.sql import StatementError

        from tests.unit.app.fakes import NAME_OF

        name = NAME_OF[statement]
        self.calls.append((name, dict(params)))
        if name == self.fail_on:
            raise StatementError("[INTERNAL_ERROR] injected failure", "INTERNAL_ERROR")
        return []


CONDITIONAL = {"decision": "condition", "conditions": ["Quarterly backtest", "Cap at 5%"],
               "condition_owner": "owner-one", "condition_due_date": "2027-03-31"}


def test_condition_rows_are_written_before_the_decision():
    writer = FakeExecutor({})
    r, _, _ = _call("/api/signoff/decisions", approval(**CONDITIONAL),
                    responses(me="approver-one", history=[REVIEW]), as_user("approver-one"),
                    writer=writer)
    assert r.status_code == 201, r.get_json()
    assert [n for n, _ in writer.calls] == ["INSERT_CONDITIONS", "INSERT_SIGNOFF"]
    rows = json.loads(writer.calls[0][1]["rows"])
    assert {c["decision_id"] for c in rows} == {writer.calls[1][1]["decision_id"]}


def test_a_failed_condition_write_never_exposes_the_approval():
    """Contract rule 3: no 'condition' approval without its condition rows."""
    writer = _FailingWriter("INSERT_CONDITIONS")
    r, _, _ = _call("/api/signoff/decisions", approval(**CONDITIONAL),
                    responses(me="approver-one", history=[REVIEW]), as_user("approver-one"),
                    writer=writer)
    assert r.status_code >= 500
    assert [n for n, _ in writer.calls] == ["INSERT_CONDITIONS"]  # the decision never ran


def test_an_appended_mark_met_row_closes_an_overdue_condition():
    from tests.unit.osfi_mrm.sqlite_registry import Registry

    reg = Registry()
    reg.model()
    d = reg.decision(decision="condition")
    reg._insert("signoff_conditions", {"condition_id": "c1", "decision_id": d,
                                      "description": "x", "owner": "o",
                                      "due_date": "2020-01-01"})
    assert reg.status()[0]["open_conditions_overdue"] == 1
    reg._insert("signoff_conditions_met", {"condition_id": "c1", "met_at": "2026-12-01 10:00:00",
                                          "met_by": "checker-one", "met_note": "done",
                                          "met_op_id": "op"})
    assert reg.status()[0]["open_conditions_overdue"] == 0
    # The condition row itself was never changed.
    (row,) = reg.db.execute("SELECT met_at FROM signoff_conditions").fetchall()
    assert row["met_at"] is None


def test_orphan_condition_rows_are_inert():
    """If the decision insert fails after the conditions were written, nothing reads them."""
    from tests.unit.osfi_mrm.sqlite_registry import Registry

    reg = Registry()
    reg.model()
    reg._insert("signoff_conditions", {"condition_id": "c1", "decision_id": "never-written",
                                      "description": "x", "owner": "o",
                                      "due_date": "2020-01-01"})
    (row,) = reg.status()
    assert row["signoff_state"] == "pending" and row["open_conditions_overdue"] == 0
    writer = _FailingWriter("INSERT_SIGNOFF")
    r, _, _ = _call("/api/signoff/decisions", approval(**CONDITIONAL),
                    responses(me="approver-one", history=[REVIEW]), as_user("approver-one"),
                    writer=writer)
    assert r.status_code >= 500
    assert [n for n, _ in writer.calls] == ["INSERT_CONDITIONS", "INSERT_SIGNOFF"]


def test_mark_met_is_a_conflict_when_another_request_got_there_first():
    resp = {"CONDITION_ITEM": [ITEM], "WHOAMI": [{"user": "checker-one"}],
            "MARK_CONDITION_MET": [{"num_affected_rows": 0}]}
    r, _ = _met({"condition_id": "c1", "met_note": "n"}, ITEM)
    assert r.status_code == 201
    ex = FakeExecutor(resp)
    r = make_app(ex).test_client().post("/api/signoff/conditions/met",
                                        json={"condition_id": "c1", "met_note": "n"},
                                        headers=as_user("checker-one"))
    assert r.status_code == 409 and "already marked met" in r.get_json()["message"]


def _overlapping_mark_met(count_reported: bool):
    """Two mark-met requests from the SAME caller that overlap: both pass the met_at check
    (each reads the row before either UPDATE lands), then both UPDATE. The fake warehouse applies
    the met_at IS NULL guard and, unless *count_reported*, omits num_affected_rows."""
    row = {**ITEM, "met_by": None, "met_op_id": None}
    state = {"after_update": False}

    def item(params):
        # A read right after an UPDATE is that request's re-read and sees the real row; any other
        # read is a request's pre-check, taken before either UPDATE landed (the overlap).
        if state["after_update"]:
            state["after_update"] = False
            return [dict(row)]
        return [{**row, "met_at": None, "met_by": None, "met_op_id": None}]

    def mark(params):
        state["after_update"] = not count_reported  # the app re-reads only without a count
        changed = row["met_at"] is None
        if changed:
            row.update(met_at="2027-01-01T00:00:00Z", met_by=params["met_by"],
                       met_op_id=params["met_op_id"])
        return [{"num_affected_rows": int(changed)}] if count_reported else []

    ex = FakeExecutor({"CONDITION_ITEM": item, "WHOAMI": [{"user": "checker-one"}],
                       "MARK_CONDITION_MET": mark})
    c = make_app(ex).test_client()
    payload = {"condition_id": "c1", "met_note": "n"}
    first = c.post("/api/signoff/conditions/met", json=payload, headers=as_user("checker-one"))
    second = c.post("/api/signoff/conditions/met", json=payload, headers=as_user("checker-one"))
    ops = [p["met_op_id"] for n, p in ex.writes if n == "MARK_CONDITION_MET"]
    return first.status_code, second.status_code, ops, row


@pytest.mark.parametrize("count_reported", [False, True])
def test_overlapping_mark_met_from_the_same_caller_succeeds_once(count_reported):
    first, second, ops, row = _overlapping_mark_met(count_reported)
    assert (first, second) == (201, 409)
    assert len(ops) == 2 and len(set(ops)) == 2  # a fresh op id per request
    assert row["met_op_id"] == ops[0]  # the first request's UPDATE is the one that landed


def test_mark_met_without_a_row_count_checks_its_own_op_id():
    def item(params, state={"n": 0}):  # noqa: B006 # first read: unmet; re-read: another op's
        state["n"] += 1
        return [ITEM] if state["n"] == 1 else [{**ITEM, "met_at": "2027-01-01",
                                                "met_by": "checker-one", "met_op_id": "other"}]

    ex = FakeExecutor({"CONDITION_ITEM": item, "WHOAMI": [{"user": "checker-one"}],
                       "MARK_CONDITION_MET": []})
    r = make_app(ex).test_client().post("/api/signoff/conditions/met",
                                        json={"condition_id": "c1", "met_note": "n"},
                                        headers=as_user("checker-one"))
    assert r.status_code == 409  # same caller as met_by, but not this request's op id


def test_latest_reviewer_lookup_breaks_ties_on_decision_id():
    from mrm_app import queries

    from tests.unit.osfi_mrm.sqlite_registry import Registry

    # Run the app's own history query on SQLite: two reviewer rows with the same decided_at.
    reg = Registry()
    at = "2026-11-05 10:00:00"
    reg.decision("approve", role="reviewer", decided_at=at, decision_id="r-1")
    reg.decision("reject", role="reviewer", decided_at=at, decision_id="r-2",
                 decided_by="reviewer-two")
    sql = queries.MODEL_SIGNOFFS.replace(
        "IDENTIFIER(:catalog || '.' || :schema || '.signoff_decisions')", "signoff_decisions")
    history = [dict(row) for row in reg.db.execute(sql, {"model_key": "cat.s.credit"})]
    assert [h["decision_id"] for h in history] == ["r-2", "r-1"]
    # The writer takes the first reviewer row as the latest: the reject, so no approval.
    r, ex = post(approval(), responses(me="approver-one", history=history))
    assert r.status_code == 409 and inserted(ex) is None


# --- process step 1 (Submit): a trusted submitted_by -----------------------------------------

def _submit(payload, me="dev-one", inv=INV, headers=None, writer=None):
    ex = FakeExecutor({"MODEL_INVENTORY": inv, "WHOAMI": [{"user": me}]})
    app = make_app(ex, writer=writer)
    r = app.test_client().post("/api/signoff/submissions", json=payload,
                               headers=headers or as_user(me))
    return r, ex, app


def test_submission_is_written_by_the_app_principal_with_proxy_attribution():
    writer = FakeExecutor({})
    r, ex, app = _submit({"model_key": "cat.s.credit", "model_version": "3", "note": "v3 ready",
                          "submitted_by": "mallory"}, me="Dev-One", writer=writer)
    assert r.status_code == 201, r.get_json()
    assert not any(n == "INSERT_SUBMISSION" for n, _ in ex.calls)  # never the caller's token
    (row,) = [p for n, p in writer.calls if n == "INSERT_SUBMISSION"]
    assert row["submitted_by"] == "Dev-One" and row["identity_source"] == "app_proxy_header"
    assert row["model_key"] == "cat.s.credit" and row["model_version"] == "3"
    assert APP_SP in app.config["SEEN_TOKENS"]


@pytest.mark.parametrize("payload, me, headers, code", [
    ({"model_key": "cat.s.credit", "model_version": "3"}, "reviewer-one", None, 403),  # not owner
    ({"model_key": "cat.s.credit", "model_version": "2"}, "dev-one", None, 409),  # stale version
    ({"model_key": "cat.s.credit", "model_version": "3"}, "dev-one",
     {"X-Forwarded-Access-Token": TOKEN, "X-Forwarded-Email": "someone-else"}, 403),
    ({"model_key": "cat.s.credit", "model_version": "3"}, "dev-one",
     {"X-Forwarded-Access-Token": TOKEN}, 401),
])
def test_submission_is_refused(payload, me, headers, code):
    r, ex, _ = _submit(payload, me=me, headers=headers)
    assert r.status_code == code and ex.writes == []


def test_the_developer_can_also_request_review():
    r, _, _ = _submit({"model_key": "cat.s.credit", "model_version": "3"}, me="builder-one")
    assert r.status_code == 201


def test_a_decision_without_a_submission_is_refused():
    r, ex = post(body(), responses(submission=[]))
    assert r.status_code == 409 and "review request" in r.get_json()["message"]
    assert inserted(ex) is None


def test_body_submitted_by_is_ignored_for_the_recorded_submitter():
    r, ex = post(body(submitted_by="someone-made-up"), responses())
    assert r.status_code == 201, r.get_json()
    assert inserted(ex)["submitted_by"] == "dev-one"
    assert r.get_json()["submission_id"] == "s-1"
    # A body naming another submitter does not let the real submitter decide.
    resp = responses(me="reviewer-one",
                     submission=[{**SUBMISSION[0], "submitted_by": "reviewer-one"}])
    r, ex = post(body(submitted_by="dev-one"), resp)
    assert r.status_code == 403 and "submitted" in r.get_json()["message"]
    assert inserted(ex) is None


def test_the_submitter_cannot_approve_their_own_submission():
    resp = responses(me="approver-one", history=[REVIEW],
                     submission=[{**SUBMISSION[0], "submitted_by": "approver-one"}])
    r, ex = post(approval(), resp)
    assert r.status_code == 403 and "submitted" in r.get_json()["message"]
    assert inserted(ex) is None


def test_the_submission_lookup_is_for_the_exact_version():
    _, ex = post(body(), responses())
    (params,) = [p for n, p in ex.calls if n == "LATEST_SUBMISSION"]
    assert params["model_key"] == "cat.s.credit" and params["model_version"] == "3"
    from mrm_app import queries

    assert "model_version <=> :model_version" in queries.LATEST_SUBMISSION
    assert "ORDER BY submitted_at DESC, submission_id DESC" in queries.LATEST_SUBMISSION

"""Sign-off data contract 0.3 (docs/signoff.md): scenarios run against the real view and
function DDL on SQLite (see sqlite_registry.py), not assertions on SQL text."""

from __future__ import annotations

import pytest

from tests.unit.osfi_mrm.sqlite_registry import EXTERNAL, Registry

HASH_A, HASH_B = "a" * 64, "b" * 64


@pytest.fixture
def reg():
    r = Registry()
    r.model()
    return r


def test_no_approver_row_is_pending(reg):
    reg.decision("approve", role="reviewer")
    assert reg.state() == "pending"
    assert reg.is_approved() is False


def test_latest_approve_with_matching_hash_is_approved(reg):
    reg.decision("approve", evidence_hash=HASH_A)
    reg.pack(HASH_A)
    assert reg.state() == "approved"
    assert reg.is_approved() is True
    assert reg.facts()["approved"] == 1


def test_condition_with_matching_hash_is_conditional(reg):
    reg.decision("condition", evidence_hash=HASH_A)
    reg.pack(HASH_A.upper())  # hashes compare case-insensitively
    assert reg.state() == "conditional"
    assert reg.is_approved() is True
    assert reg.facts()["conditional"] == 1


@pytest.mark.parametrize("later", ["reject", "exempt", "remediate", "approve_with_conditions",
                                   "unknown", None])
def test_a_later_approver_row_of_any_other_value_rejects(reg, later):
    """An older approval does not stay in force: the latest approver row decides (3.1/3.4)."""
    reg.decision("approve", evidence_hash=HASH_A, decided_at="2026-11-01 10:00:00")
    reg.decision(later, decided_at="2026-11-02 10:00:00")
    reg.pack(HASH_A)
    (row,) = reg.status()
    assert row["signoff_state"] == "rejected"
    assert row["decision"] == later and row["review_trigger"] is None
    assert reg.is_approved() is False
    assert reg.facts()["approved"] == 0


def test_a_null_decision_on_an_approver_row_is_rejected_not_pending(reg):
    reg.decision(None)
    assert reg.state() == "rejected"


def test_a_later_approval_restores_approved(reg):
    reg.decision("exempt", decided_at="2026-11-01 10:00:00")
    reg.decision("approve", evidence_hash=HASH_A, decided_at="2026-11-02 10:00:00")
    reg.pack(HASH_A)
    assert reg.state() == "approved" and reg.is_approved() is True


@pytest.mark.parametrize("ids, expected", [
    (("d-1", "d-2"), "rejected"),   # the reject has the larger decision_id
    (("d-2", "d-1"), "approved"),   # the approve has the larger decision_id
])
def test_decided_at_tie_breaks_on_decision_id(reg, ids, expected):
    at = "2026-11-05 10:00:00"
    reg.decision("approve", decided_at=at, decision_id=ids[0], evidence_hash=HASH_A)
    reg.decision("reject", decided_at=at, decision_id=ids[1])
    reg.pack(HASH_A)
    assert reg.state() == expected


def test_reviewer_columns_use_the_same_order(reg):
    at = "2026-11-05 10:00:00"
    reg.decision("reject", role="reviewer", decided_at=at, decision_id="r-1")
    reg.decision("approve", role="reviewer", decided_at=at, decision_id="r-2")
    (row,) = reg.status()
    assert row["reviewer_decision"] == "approve"


def test_latest_row_from_another_source_system_counts(reg):
    reg.decision("approve", evidence_hash=HASH_A, decided_at="2026-11-01 10:00:00")
    reg.decision("reject", decided_at="2026-11-02 10:00:00", source_system="rs_review",
                 identity_source="app_proxy_header")
    assert reg.state() == "rejected"
    reg.decision("approve", decided_at="2026-11-03 10:00:00", source_system="rs_review",
                 evidence_hash=HASH_A)
    reg.pack(HASH_A)
    assert reg.state() == "approved" and reg.is_approved() is True


@pytest.mark.parametrize("role, decision", [("security", "reject"), ("committee", "remediate"),
                                            ("committee", "approve"), ("security", None)])
def test_security_and_committee_rows_do_not_affect_the_state(reg, role, decision):
    reg.decision("approve", evidence_hash=HASH_A, decided_at="2026-11-01 10:00:00")
    reg.decision(decision, role=role, decided_at="2026-11-09 10:00:00")
    reg.pack(HASH_A)
    assert reg.state() == "approved" and reg.is_approved() is True


def test_an_approval_of_another_version_does_not_count(reg):
    reg.decision("approve", model_version="2", evidence_hash=HASH_A)
    reg.pack(HASH_A)
    assert reg.state() == "pending" and reg.is_approved() is False


@pytest.mark.parametrize("decision_hash, pack_hash, state", [
    (None, HASH_A, "approved"),     # no hash on the decision
    (HASH_A, None, "approved"),     # no current pack
    (None, None, "approved"),
    (HASH_A, HASH_B, "stale"),      # the pack changed after the approval
])
def test_is_approved_needs_both_hashes_and_a_match(reg, decision_hash, pack_hash, state):
    reg.decision("approve", evidence_hash=decision_hash)
    if pack_hash:
        reg.pack(pack_hash)
    assert reg.state() == state
    assert reg.is_approved() is False


def test_stale_and_review_triggers_apply_only_to_approvals(reg):
    reg.decision("reject", evidence_hash=HASH_A, next_review_date="2020-01-01")
    reg.pack(HASH_B)
    (row,) = reg.status()
    assert row["signoff_state"] == "rejected" and row["review_trigger"] is None


def test_overdue_approval_is_review_due_and_not_counted_approved(reg):
    reg.decision("approve", evidence_hash=HASH_A, next_review_date="2020-01-01")
    reg.pack(HASH_A)
    (row,) = reg.status()
    assert (row["signoff_state"], row["review_trigger"]) == ("review_due", "overdue")
    assert reg.is_approved() is False
    facts = reg.facts()
    assert facts["approved"] == 0 and facts["overdue"] == 1


def test_decommissioned_model_is_never_approved():
    reg = Registry()
    reg.model(status="decommissioned")
    reg.decision("approve", evidence_hash=HASH_A)
    reg.pack(HASH_A)
    assert reg.state() == "decommissioned" and reg.is_approved() is False


def test_duplicate_evidence_pack_rows_do_not_duplicate_status_rows(reg):
    reg.decision("approve", evidence_hash=HASH_B)
    reg.pack(HASH_A, built_at="2026-11-01 09:00:00")
    reg.pack(HASH_B, built_at="2026-11-03 09:00:00")   # the latest build
    reg.pack(HASH_A, built_at="2026-11-02 09:00:00")
    rows = reg.status()
    assert len(rows) == 1 and rows[0]["current_evidence_hash"] == HASH_B
    assert rows[0]["signoff_state"] == "approved" and reg.is_approved() is True
    assert reg.facts()["approved"] == 1  # one facts row, not three


def test_duplicate_evidence_pack_rows_with_the_same_built_at_pick_one(reg):
    reg.decision("approve", evidence_hash=HASH_A)
    reg.pack(HASH_A, built_at="2026-11-01 09:00:00")
    reg.pack(HASH_A, built_at="2026-11-01 09:00:00")
    assert len(reg.status()) == 1


def test_an_external_evidence_packs_source_is_read():
    reg = Registry(evidence_packs=EXTERNAL)
    reg.model()
    reg.decision("approve", evidence_hash=HASH_A)
    reg.pack(HASH_A)
    assert reg.packs_table == "ext_evidence_packs"
    assert reg.state() == "approved" and reg.is_approved() is True


def test_exemption_rows_do_not_create_status_rows():
    """An exemption names a model outside the inventory (model_version NULL): no status row."""
    reg = Registry()
    reg.model()
    reg.decision("exempt", model_key="cat.s.toy", model_version=None)
    assert reg.status("cat.s.toy") == [] and len(reg.status()) == 1


def test_model_facts_residual_risk_only_from_an_approval(reg):
    reg.decision("approve", evidence_hash=HASH_A, residual_risk="high",
                 decided_at="2026-11-01 10:00:00")
    assert reg.facts()["residual_risk"] == "high"
    reg.decision("reject", residual_risk="high", decided_at="2026-11-02 10:00:00")
    assert reg.facts()["residual_risk"] is None

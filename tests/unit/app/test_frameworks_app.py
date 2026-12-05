"""Framework readiness reads and the control attestation write path."""

from __future__ import annotations

import pytest

from tests.unit.app.fakes import OBO, FakeExecutor, make_app

TARGET = [{"model_key": "cat.s.credit", "model_version": "3", "model_owner": "dev-one",
           "developer": "builder-one", "control_known": 1}]


def attest(payload, me="reviewer-one", target=TARGET):
    ex = FakeExecutor({"ATTESTATION_TARGET": target, "WHOAMI": [{"user": me}],
                       "INSERT_ATTESTATION": []})
    r = make_app(ex).test_client().post("/api/frameworks/attestations", json=payload,
                                        headers=OBO)
    return r, [p for n, p in ex.calls if n == "INSERT_ATTESTATION"]


def body(**over):
    b = {"model_key": "cat.s.credit", "control_id": "development.methodology", "status": "met",
         "note": "Methodology document reviewed; assumptions justified.",
         "evidence_uri": "/Volumes/cat/s/evidence/credit/methodology.pdf"}
    b.update(over)
    return b


def test_attestation_is_appended_as_the_signed_in_user():
    r, ins = attest(body())
    assert r.status_code == 201 and r.get_json()["attested_by"] == "reviewer-one"
    assert ins[0]["control_id"] == "development.methodology" and ins[0]["status"] == "met"
    assert ins[0]["model_version"] == ""  # every version unless this_version_only
    r, ins = attest(body(this_version_only=True))
    assert ins[0]["model_version"] == "3"


@pytest.mark.parametrize("over,code,msg", [
    ({"status": "maybe"}, 400, "status"),
    ({"note": " "}, 400, "note"),
    ({"evidence_uri": ""}, 400, "evidence link"),
    ({"evidence_uri": "file:///tmp/x"}, 400, "evidence_uri"),
    ({"valid_until": "2001-01-01"}, 400, "past"),
    ({"valid_until": "soon"}, 400, "YYYY-MM-DD"),
])
def test_attestation_validation(over, code, msg):
    r, ins = attest(body(**over))
    assert r.status_code == code and msg in r.get_json()["message"] and not ins


def test_not_met_needs_no_evidence_link():
    r, ins = attest(body(status="not_met", evidence_uri=""))
    assert r.status_code == 201 and ins


@pytest.mark.parametrize("me", ["dev-one", "builder-one"])
def test_owner_and_developer_cannot_attest_their_model(me):
    r, ins = attest(body(), me=me)
    assert r.status_code == 403 and "Independence" in r.get_json()["message"] and not ins


def test_unknown_model_or_control_is_404():
    r, _ = attest(body(), target=[])
    assert r.status_code == 404
    r, _ = attest(body(), target=[{**TARGET[0], "control_known": 0}])
    assert r.status_code == 404 and "control" in r.get_json()["message"]


def test_summary_attaches_status_counts():
    ex = FakeExecutor({
        "FRAMEWORKS": [{"framework_id": "US_Fed_SR-26-2_Revised-MRM-Guidance_2026",
                        "review": "draft", "requirements": 14}],
        "FRAMEWORK_STATUS_COUNTS": [
            {"framework_id": "US_Fed_SR-26-2_Revised-MRM-Guidance_2026", "status": "gap", "n": 3},
            {"framework_id": "US_Fed_SR-26-2_Revised-MRM-Guidance_2026", "status": "pending",
             "n": 11}]})
    c = make_app(ex).test_client()
    d = c.get("/api/frameworks?model=cat.s.credit", headers=OBO).get_json()
    assert d["frameworks"][0]["status"] == {"gap": 3, "pending": 11}
    params = next(p for n, p in ex.calls if n == "FRAMEWORK_STATUS_COUNTS")
    assert params["model_key"] == "cat.s.credit"


def test_unknown_or_malformed_framework_is_404():
    c = make_app(FakeExecutor({"FRAMEWORKS": []})).test_client()
    assert c.get("/api/frameworks/nope_framework", headers=OBO).status_code == 404
    assert c.get("/api/frameworks/..", headers=OBO).status_code == 404


def test_an_institution_wide_attestation_needs_only_a_known_control():
    ex = FakeExecutor({"CONTROL_KNOWN": [{"control_known": 1}], "WHOAMI": [{"user": "dev-one"}],
                       "INSERT_ATTESTATION": []})
    c = make_app(ex).test_client()
    r = c.post("/api/frameworks/attestations", headers=OBO, json=body(
        model_key="*", control_id="governance.framework", this_version_only=True))
    assert r.status_code == 201
    ins = next(p for n, p in ex.calls if n == "INSERT_ATTESTATION")
    assert ins["model_key"] == "*" and ins["model_version"] == ""
    assert not [n for n, _ in ex.calls if n == "ATTESTATION_TARGET"]

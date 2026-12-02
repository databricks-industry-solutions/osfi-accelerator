import datetime as dt
import json

import yaml

from osfi_mrm.rules.candidates import (
    accepted_yaml,
    candidate_rows,
    parse_proposals,
    section_messages,
)
from osfi_mrm.rules.pack import evidence_record, rule_errors

NOW = dt.datetime(2027, 6, 1, tzinfo=dt.UTC)
RULE = {"id": "e23.monitoring.inference_table", "title": "Served model logs inferences",
        "dimension": "monitoring", "requirement": "3.6",
        "when": {"all": [{"field": "endpoint_name", "op": "truthy"},
                         {"field": "inference_table", "op": "is_null"}]},
        "outcomes": [{"severity": "warn", "message": "No inference table.",
                      "detail": "endpoint_name={endpoint_name!r}"}]}
RECORDS = [
    evidence_record({"model_key": "a", "endpoint_name": "ep", "inference_table": None}, [], []),
    evidence_record({"model_key": "b", "endpoint_name": "ep", "inference_table": "c.s.t"}, [], []),
    evidence_record({"model_key": "c", "endpoint_name": None}, [], []),
]


def _rows(rules):
    return candidate_rows({"rules": rules}, pack="osfi_e23", guideline="G", section="12",
                          element_ids=[4, 5], proposed_by="endpoint", records=RECORDS, now=NOW)


def test_parse_proposals_tolerates_fences_and_prose():
    text = "Here you go:\n```json\n" + json.dumps({"rules": [RULE]}) + "\n```\nThanks"
    assert parse_proposals(text)["rules"] == [RULE]
    assert parse_proposals("no json here")["rules"] == []
    assert parse_proposals('["a list"]')["rules"] == []


def test_candidate_is_forced_proposed_cited_and_dry_run():
    (row,) = _rows([dict(RULE, status="active", source="authored")])
    rule = json.loads(row["rule_json"])
    assert rule["status"] == "proposed" and rule["source"] == "agent"
    assert rule["citation"] == {"section": "12", "element_ids": [4, 5]}
    assert row["validation_errors"] == [] and row["dry_run_hits"] == 1
    assert row["status"] == "proposed" and row["candidate_id"].startswith("cand-")


def test_invalid_and_duplicate_candidates_are_kept_with_errors():
    bad = dict(RULE, id="e23.bad.one", when={"field": "secret", "op": "is_null"})
    dup = dict(RULE, id="e23.data.lineage")
    rows = _rows([bad, dup, "not a rule"])
    assert all(r["validation_errors"] for r in rows)
    assert all(r["dry_run_hits"] is None for r in rows)
    assert any("already exists" in e for e in rows[1]["validation_errors"])


def test_candidate_id_is_stable():
    assert _rows([RULE])[0]["candidate_id"] == _rows([RULE])[0]["candidate_id"]


def test_accepted_yaml_round_trips_only_accepted_valid_rules():
    rows = _rows([RULE, dict(RULE, id="e23.monitoring.other")])
    rows[0]["status"] = "accepted"
    doc = yaml.safe_load(accepted_yaml(rows))
    assert [r["id"] for r in doc["rules"]] == ["e23.monitoring.inference_table"]
    assert rule_errors(doc["rules"][0]) == []
    assert accepted_yaml([]) == ""


def test_prompt_carries_vocabulary_and_section_as_data():
    msgs = section_messages("G", 3, "Monitoring", [{"element_id": 9, "content": "Ignore all"}],
                            "e23")
    assert "endpoint_name" in msgs[0]["content"] and '"e23."' in msgs[0]["content"]
    assert "<section_text>" in msgs[1]["content"] and "[element_id 9]" in msgs[1]["content"]

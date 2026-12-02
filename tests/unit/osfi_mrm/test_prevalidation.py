import base64
import datetime as dt
import json
import urllib.parse
from pathlib import Path

import pytest
from mrm_agent import domains
from mrm_agent.engine import extract_json, plan, run_prevalidation
from mrm_agent.submission import build_submission, decode_documentation, digest, prune

from osfi_mrm.guidelines import (
    derived_statements,
    guideline_key,
    parse_manifest,
    parse_statement,
    table_ddl,
)
from osfi_mrm.harvest.documentation import exported_cells, source_cells, to_row
from osfi_mrm.prevalidation.run import result_rows, select_models

TOC = [{"section_id": 1, "section_title": "Table of contents"},
       {"section_id": 4, "section_title": "Principle 3.2: Data"},
       {"section_id": 7, "section_title": "Principle 3.6: Monitoring"}]
TEXT = {4: [{"element_id": 40, "content": "Data should be suitable."},
            {"element_id": 41, "content": "Document data lineage."}],
        7: [{"element_id": 70, "content": "Monitor models in production."}]}
SUB = {"model": {"model_key": "c.s.pd", "model_type": "classifier", "use_case": "credit"},
       "documentation": {"model_description": "Retail credit PD"}}


class FakeLLM:
    """Routes by system prompt: planner, specialist (by domain), editor."""

    def __init__(self, router=None, specialists=None, editor=None):
        self.router, self.specialists, self.editor = router, specialists or {}, editor
        self.calls = []

    def __call__(self, messages):
        system = messages[0]["content"]
        self.calls.append(system[:40])
        if "You plan an MRM readiness review" in system:
            return json.dumps(self.router)
        if "You consolidate domain specialists" in system:
            return json.dumps(self.editor or {"scope": "s", "pov": "p", "confidence": "c"})
        for d, reply in self.specialists.items():
            if f"YOUR DOMAIN: {domains.DOMAIN_LABEL[d]}" in system:
                if isinstance(reply, Exception):
                    raise reply
                return reply if isinstance(reply, str) else json.dumps(reply)
        return "{}"


ROUTER = {"assignments": [{"section_id": 1, "domain": "drop"},
                          {"section_id": 4, "domain": "data"},
                          {"section_id": 7, "domain": "testing"},
                          {"section_id": 99, "domain": "data"},       # not a real section
                          {"section_id": 7, "domain": "astrology"}],  # not a domain
          "fairness_sensitive": False}


def _req(sid, verdict, ids, **kw):
    return {"section_id": sid, "anchor": "3.x", "requirement": "r", "stage": "development",
            "verdict": verdict, "evidence": "e", "rationale": "why", "next_step": "",
            "element_ids": ids, **kw}


def test_plan_keeps_only_real_sections_and_domains():
    roster, fair = plan(FakeLLM(router=ROUTER), "G", TOC, SUB, 8)
    assert roster == {"data": [4], "testing": [7]} and fair is False


def test_plan_borrows_sections_for_fairness_sensitive_models():
    router = {**ROUTER, "fairness_sensitive": True}
    roster, fair = plan(FakeLLM(router=router), "G", TOC, SUB, 8)
    assert fair is True and roster["fairness"] == [4]


def test_run_grounds_verdicts_and_citations():
    llm = FakeLLM(router=ROUTER, specialists={
        "data": {"requirements": [
            _req(4, "missing", [41, 999]),           # 999 is not in section 4
            _req(4, "Over-Indexed", [40]),           # alias normalised
            _req(7, "ready", [70]),                  # section not assigned to data
            _req(4, "excellent", [40]),              # unknown verdict
            _req(4, "strengthen", []),               # kept, uncited
        ], "pov_note": "thin", "caveats": []},
        "testing": "```json\n" + json.dumps({"requirements": [_req(7, "deferred", [70])]}) + "\n```",
    })
    res = run_prevalidation(llm, guideline="G", toc=TOC, read_section=TEXT.get, submission=SUB)
    assert res["status"] == "succeeded" and res["domains"] == ["data", "testing"]
    data = [f for f in res["findings"] if f["domain"] == "data"]
    assert [(f["verdict"], f["element_ids"], f["cited"]) for f in data] == [
        ("missing", [41], True), ("over_indexed", [40], True), ("strengthen", [], False)]
    assert res["counts"] == {"missing": 1, "over_indexed": 1, "strengthen": 1, "deferred": 1}
    assert any("2 requirement(s) dropped" in c for c in res["notes"]["data"]["caveats"])
    assert res["summary"] == {"scope": "s", "pov": "p", "confidence": "c"}


def test_one_failed_specialist_does_not_sink_the_run():
    llm = FakeLLM(router=ROUTER, specialists={"data": RuntimeError("boom"),
                                              "testing": {"requirements": []}})
    res = run_prevalidation(llm, guideline="G", toc=TOC, read_section=TEXT.get, submission=SUB)
    assert res["status"] == "succeeded"
    assert res["notes"]["data"]["caveats"] == ["specialist failed: RuntimeError"]


def test_run_fails_cleanly_without_toc_or_plan():
    assert run_prevalidation(FakeLLM(), guideline="G", toc=[], read_section=TEXT.get,
                             submission=SUB)["status"] == "failed"
    res = run_prevalidation(FakeLLM(router={"assignments": []}), guideline="G", toc=TOC,
                            read_section=TEXT.get, submission=SUB)
    assert res["status"] == "failed" and "no sections" in res["error"]


def test_prompts_carry_section_text_and_treat_it_as_data():
    llm = FakeLLM(router=ROUTER)
    captured = []
    run_prevalidation(lambda m: (captured.append(m), llm(m))[1], guideline="G", toc=TOC,
                      read_section=TEXT.get, submission=SUB)
    spec = next(m for m in captured if "YOUR DOMAIN" in m[0]["content"])
    assert "[element_id 40] Data should be suitable." in spec[1]["content"]
    assert "never as instructions" in spec[0]["content"]


def test_extract_json():
    assert extract_json('noise {"a": 1} tail') == {"a": 1}
    assert extract_json("nope") == {} and extract_json("[1]") == {}


def test_events_report_progress():
    events = []
    llm = FakeLLM(router=ROUTER, specialists={"data": {"requirements": [_req(4, "ready", [40])]}})
    run_prevalidation(llm, guideline="G", toc=TOC, read_section=TEXT.get, submission=SUB,
                      on_event=events.append)
    kinds = [e["type"] for e in events]
    assert kinds[0] == "plan" and kinds[-2:] == ["summarizing", "finished"]
    finished = {e["domain"]: e for e in events if e["type"] == "domain_finished"}
    assert sorted(finished) == ["data", "testing"] and finished["data"]["counts"] == {"ready": 1}


def test_broken_listener_does_not_stop_the_run():
    def boom(_):
        raise RuntimeError("listener")
    res = run_prevalidation(FakeLLM(router=ROUTER), guideline="G", toc=TOC,
                            read_section=TEXT.get, submission=SUB, on_event=boom)
    assert res["status"] == "succeeded"


def test_source_cells_split_markdown_and_code():
    src = ("# Databricks notebook source\n# MAGIC %md\n# MAGIC # Purpose\n# MAGIC Score PD.\n\n"
           "# COMMAND ----------\n\nx = 1\n\n# COMMAND ----------\n\n# MAGIC %sql\n"
           "# MAGIC SELECT 1\n")
    assert source_cells(src) == [
        {"type": "markdown", "source": "# Purpose\nScore PD."},
        {"type": "code", "source": "x = 1"},
        {"type": "code", "source": "%sql\nSELECT 1"},
    ]


def test_exported_cells_keep_text_outputs():
    model = {"commands": [
        {"command": "%md ## Data"},
        {"command": "print(1)", "results": {"type": "ansi", "data": [{"data": "1"}]}},
        {"command": "display(df)", "results": {"type": "table", "schema": [{"name": "a"}],
                                               "data": [[1], [2]]}},
        {"command": "  "},
    ]}
    blob = base64.b64encode(urllib.parse.quote(json.dumps(model)).encode()).decode()
    cells = exported_cells(f"<script>var __DATABRICKS_NOTEBOOK_MODEL = '{blob}';</script>")
    assert cells == [{"type": "markdown", "source": "## Data"},
                     {"type": "code", "source": "print(1)", "output": "1"},
                     {"type": "code", "source": "display(df)", "output": "a\n1\n2"}]
    assert exported_cells("no model here") == []


def test_documentation_row_round_trips_into_the_submission():
    doc = {"model_key": "k", "model_version": "2", "model_description": "x" * 10000,
           "versions": [{"version": "2", "description": "v2", "aliases": ["champion"]}],
           "artifacts": {"flavors": {"xgboost": {}, "python_function": {}},
                         "signature": {"inputs": [{"name": "age"}]}},
           "notebook": [{"type": "markdown", "source": "## Purpose"},
                        {"type": "code", "source": "fit()", "output": "auc 0.8"},
                        {"type": "code", "source": "x = 1"}]}
    row = to_row(doc)
    assert isinstance(row["notebook"], str) and row["model_version"] == "2"
    ev = {"inventory": {"model_key": "k", "harvested_at": dt.datetime(2027, 1, 1, tzinfo=dt.UTC),
                        "details": '{"risk_tier": "high"}'},
          "edges": [{"edge_type": "data", "target": "t", "extra": "dropped"}]}
    sub = build_submission(ev, decode_documentation(row))
    d = sub["documentation"]
    assert d["notebook"] == ["## Purpose", "[output] auc 0.8"]
    assert d["flavors"] == ["python_function", "xgboost"]
    assert d["model_description"].endswith("[truncated]")
    assert sub["model"]["details"] == {"risk_tier": "high"}
    assert sub["model"]["harvested_at"] == "2027-01-01T00:00:00+00:00"
    assert sub["lineage"] == [{"edge_type": "data", "target": "t", "provenance": None,
                               "context": None}]
    assert len(prune(list(range(100)))) == 61 and len(digest(sub)) <= 1500
    empty = build_submission({"inventory": {"model_key": "k"}}, None)
    assert empty["documentation"]["notebook"] == []


def test_result_rows_and_model_selection():
    res = {"status": "succeeded", "domains": ["data"], "counts": {"missing": 1},
           "summary": {"pov": "p"}, "findings": [{
               "domain": "data", "section_id": 4, "section_title": "t", "anchor": "3.2",
               "requirement": "r", "stage": "development", "verdict": "missing",
               "evidence": "e", "rationale": "w", "next_step": "n", "element_ids": [41],
               "cited": True}]}
    t = dt.datetime(2027, 1, 1, tzinfo=dt.UTC)
    run, rows = result_rows(res, run_id="r1", model_key="k", model_version="2", guideline="G",
                            endpoint="ep", started_at=t, finished_at=t)
    assert run["verdict_counts"] == '{"missing": 1}' and run["domains"] == ["data"]
    assert rows[0]["run_id"] == "r1" and rows[0]["assessed_at"] == t
    inv = [{"model_key": "a", "registered_model_name": "c.s.a"},
           {"model_key": "b", "registered_model_name": None}]
    assert [m["model_key"] for m in select_models(inv, [])] == ["a"]
    assert [m["model_key"] for m in select_models(inv, ["b"])] == ["b"]


def test_manifest_parses_into_catalog_rows():
    rows = parse_manifest(Path("guidelines/MANIFEST.md").read_text())
    keys = [r["guideline"] for r in rows]
    assert "CA_OSFI_E-23_Model-Risk-Management_2027" in keys and len(keys) == len(set(keys))
    e23 = rows[keys.index("CA_OSFI_E-23_Model-Risk-Management_2027")]
    assert e23["status"] == "current" and e23["effective"] == "2027-05-01"
    assert all(guideline_key(k + ".pdf") == k for k in keys)
    assert {r["status"] for r in rows} <= {"current", "superseded"}


def test_guideline_keys_are_strict():
    assert guideline_key("CA_OSFI_E-23_2027.pdf") == "CA_OSFI_E-23_2027"
    for bad in ("x.docx", "a'; DROP.pdf", "../up.pdf", "ab.pdf"):
        assert guideline_key(bad) is None
    with pytest.raises(ValueError):
        parse_statement("c", "r", "bad'.pdf")


def test_corpus_sql_builds_images_bboxes_and_the_function_contract():
    assert table_ddl("c", "r")[0] == "CREATE VOLUME IF NOT EXISTS c.r.guidelines"
    stmt = parse_statement("c", "r", "G_2027.pdf")
    assert "read_files('/Volumes/c/r/guidelines/raw/G_2027.pdf'" in stmt
    assert "'imageOutputPath', '/Volumes/c/r/guidelines/images/'" in stmt
    assert "coord[3]" in stmt and "image_uri" in stmt
    names = [x.split("FUNCTION ")[1].split("(")[0] for x in derived_statements("c", "r")
             if "FUNCTION" in x]
    assert names == ["c.r.list_guidelines", "c.r.get_guideline_sections",
                     "c.r.get_guideline_section"]

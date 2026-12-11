import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from osfi_mrm.frameworks import parse
from osfi_mrm.frameworks.contract import (
    ContractError,
    active_control_ids,
    ground_quote,
    load_controls,
    validate_controls,
    validate_framework,
    with_automation,
)
from osfi_mrm.frameworks.store import (
    control_status_view_ddl,
    framework_status_view_ddl,
    read_maps,
    requirement_rows,
    seed_maps,
)
from osfi_mrm.rules.pack import automated_controls, default_packs

ROOT = Path(__file__).resolve().parents[3]
SEED = ROOT / "frameworks"
CONTROLS = load_controls()
IDS = active_control_ids(CONTROLS)
AUTOMATED = automated_controls()
E23 = "CA_OSFI_E-23_Model-Risk-Management_2027"


def _doc(**kw):
    doc = {
        "contract": "osfi-mrm/framework@1", "framework_id": "ACME_Policy", "title": "ACME",
        "source": {"document": "ACME.pdf"}, "review": "draft",
        "requirements": [{"id": "4.1", "title": "Inventory", "quote": "Keep an inventory.",
                          "page": 2, "controls": ["governance.inventory"]}],
    }
    doc.update(kw)
    return doc


# --- control catalog -----------------------------------------------------------------------------

def test_every_shipped_rule_names_a_known_control():
    for pack in default_packs():
        for r in pack.rules:
            assert r.controls, f"{r.id} names no control"
            assert set(r.controls) <= IDS


def test_rules_automate_at_least_eleven_controls():
    # 11 of 26 at the time of writing; a drop means a rule lost its controls.
    assert len(AUTOMATED) >= 11


def test_each_e23_rule_shares_a_control_with_the_requirement_it_cites():
    """A failing E-23 rule must surface under the E-23 requirement the pack cites."""
    reqs = {r["id"]: set(r["controls"]) for r in
            yaml.safe_load((SEED / f"{E23}.yaml").read_text())["requirements"]}
    [pack] = [p for p in default_packs() if p.guideline == E23]
    for r in pack.rules:
        key = f"Principle {r.requirement}" if r.requirement[0].isdigit() else r.requirement
        assert key in reqs, f"{r.id}: {key} is not in the E-23 map"
        assert reqs[key] & set(r.controls), f"{r.id}: no control shared with {key}"


def test_catalog_rejects_bad_domain_and_unknown_fields():
    bad = {"contract": "osfi-mrm/controls@1", "controls": [
        {"id": "gov.x", "domain": "gov", "stage": "development", "title": "t",
         "description": "d"},
        {"id": "data.y", "domain": "data", "stage": "development", "title": "t",
         "description": "d", "gap_rule": "ownership"},
    ]}
    with pytest.raises(ContractError) as e:
        validate_controls(bad)
    assert any("domain" in m for m in e.value.errors)
    assert any("unknown field gap_rule" in m for m in e.value.errors)


def test_with_automation_flags_controls_and_the_prompt_marks_them():
    marked = with_automation(CONTROLS, {"governance.inventory"})
    assert [c["id"] for c in marked if c["automated"]] == ["governance.inventory"]
    prompt = parse.catalog_prompt(marked)
    assert "governance.inventory [checked automatically]" in prompt
    assert "governance.ownership [checked automatically]" not in prompt


# --- framework contract --------------------------------------------------------------------------

def test_seeded_maps_validate_and_are_named_by_id():
    docs = read_maps(SEED, IDS)
    assert docs, "no seeded maps"
    for d in docs:
        assert parse.framework_id_for(d["source"]["document"]) == d["framework_id"]


def test_seeded_maps_use_every_automated_control():
    used = {c for d in read_maps(SEED, IDS) for r in d["requirements"] for c in r["controls"]}
    assert AUTOMATED <= used


def test_seeded_maps_are_in_the_guideline_catalog():
    from osfi_mrm.guidelines import parse_manifest
    keys = {r["guideline"] for r in parse_manifest((ROOT / "guidelines" / "MANIFEST.md").read_text())}
    assert {d["framework_id"] for d in read_maps(SEED, IDS)} <= keys


def test_valid_minimal_framework():
    assert validate_framework(_doc(), IDS)["framework_id"] == "ACME_Policy"


def test_an_approved_map_names_its_reviewer_and_date():
    with pytest.raises(ContractError) as e:
        validate_framework(_doc(review="approved"), IDS)
    assert {"an approved map needs reviewed_by",
            "an approved map needs reviewed_at (YYYY-MM-DD)"} <= set(e.value.errors)
    ok = _doc(review="approved", reviewed_by="Model risk committee", reviewed_at="2026-12-05")
    assert validate_framework(ok, IDS)["review"] == "approved"


@pytest.mark.parametrize("change, message", [
    ({"framework_id": "A"}, "framework_id"),
    ({"framework_id": "../etc"}, "framework_id"),
    ({"review": "final"}, "review"),
    ({"extra": 1}, "unknown field extra"),
    ({"source": {}}, "source"),
    ({"requirements": []}, "non-empty"),
    ({"requirements": [{"id": "1", "title": "t", "quote": "q", "controls": ["nope.x"]}]},
     "unknown control ids"),
    ({"requirements": [{"id": "1", "title": "t", "quote": "q", "controls": []},
                       {"id": "1", "title": "t", "quote": "q", "controls": []}]}, "duplicate id"),
    ({"requirements": [{"id": "1", "title": "t", "controls": []}]}, "quote is required"),
    ({"requirements": [{"id": "1", "title": "t", "quote": "q", "page": 0, "controls": []}]},
     "page"),
    ({"requirements": [{"id": "1", "title": "t", "quote": "q", "controls": [
        "governance.inventory", "governance.ownership", "governance.roles", "data.lineage",
        "data.quality", "fairness.bias", "fairness.explainability", "governance.framework",
        "governance.risk_rating", "governance.roles", "development.purpose", "testing.monitoring"]}]},
     "at most 10"),
])
def test_invalid_frameworks_are_rejected(change, message):
    with pytest.raises(ContractError) as e:
        validate_framework(_doc(**change), IDS)
    assert any(message in m for m in e.value.errors), e.value.errors


def test_unmapped_requirement_is_valid():
    doc = _doc(requirements=[{"id": "9", "title": "t", "quote": "q", "controls": []}])
    validate_framework(doc, IDS)


# --- grounding -----------------------------------------------------------------------------------

def test_ground_quote_tolerates_extraction_noise():
    page = "Models should be\n deployed in an “environment” with change-\ncontrol processes."
    assert ground_quote('models should be deployed in an "environment" with change-control', page)
    assert not ground_quote("models must be deployed", page)


def test_ground_quote_ignores_line_wraps_inside_cjk_words():
    page = "取締役会等は、モデル・リス\nクを包括的に管\n理するための態勢を構築すべきである。"
    assert ground_quote("モデル・リスクを包括的に管理するための態勢を構築すべきである。", page)
    assert not ground_quote("モデル・リスクを管理する", page)
    assert not ground_quote("modelrisk", "model\nrisk")  # Latin line breaks stay word boundaries


def test_chunk_pages_is_page_aligned():
    pages = [(1, "a " * 4), (2, "b " * 4), (3, "c " * 10)]
    assert [[n for n, _ in c] for c in parse.chunk_pages(pages, max_words=8)] == [[1, 2], [3]]


def test_ground_rejects_invented_quotes_and_fixes_pages():
    chunk = [(1, "Intro text. P1 P2"), (2, "Institutions should track all models.")]
    items = [
        {"id": "P1", "title": "Track", "quote": "Institutions should track all models.",
         "page": 1, "controls": [{"id": "governance.inventory", "evidence": "track all models"},
                                 {"id": "made.up", "evidence": "track all models"},
                                 {"id": "governance.ownership", "evidence": "a named owner"}]},
        {"id": "P2", "title": "Fake", "quote": "Institutions must validate daily.", "page": 2,
         "controls": []},
        "junk",
    ]
    kept, rejects = parse.ground(items, chunk, IDS)
    assert [(r["id"], r["page"], r["controls"]) for r in kept] == [
        ("P1", 2, ["governance.inventory"])]
    assert any("made.up" in r for r in rejects)
    assert any("governance.ownership, evidence" in r for r in rejects)
    assert kept[0]["rationale"] == 'governance.inventory: "track all models"'
    assert any(r.startswith("P2: rejected") for r in rejects)
    assert any("non-object" in r for r in rejects)


def test_ground_accepts_quotes_across_a_page_break_but_not_spliced_ones():
    chunk = [(4, "III IV a sound model can exhibit high"),
             (5, "model risk if it is misapplied, or misused.")]
    ok = {"id": "III", "title": "t", "page": 4, "controls": [],
          "quote": "A sound model can exhibit high model risk if it is misapplied."}
    spliced = {**ok, "id": "IV", "quote": "A sound model can exhibit high risk if it is misapplied"}
    kept, rejects = parse.ground([ok, spliced], chunk, IDS)
    assert [(r["id"], r["page"]) for r in kept] == [("III", 4)]
    assert len(rejects) == 1 and rejects[0].startswith("IV: rejected")


def test_ground_cuts_long_quotes_to_a_verbatim_prefix():
    sentence = "Models should be monitored " + "carefully and " * 40 + "often."
    item = {"id": "3.6", "title": "t", "quote": sentence, "controls": []}
    [kept], _ = parse.ground([item], [(1, "3.6 " + sentence)], IDS)
    assert len(kept["quote"]) <= 400 and sentence.startswith(kept["quote"])


def test_ground_rejects_invented_headings_and_trims_spliced_quotes():
    text = ("IV. MODEL DEVELOPMENT AND MODEL USE Model Use Effective use depends on limits. "
            "Use enables assessment. User feedback helps. Misuse adds risk.")
    items = [
        {"id": "Model Use", "title": "Use", "controls": [],
         "quote": "Effective use depends on limits. Use enables assessment. Misuse adds risk."},
        {"id": "Aggregate risk", "title": "Invented", "controls": [],
         "quote": "Effective use depends on limits."},
        {"id": "Effective use", "title": "Printed but not a heading", "controls": [],
         "quote": "Effective use depends on limits."},
    ]
    headings = parse.heading_titles(["IV. MODEL DEVELOPMENT AND MODEL USE", "Model Use"])
    kept, notes = parse.ground(items, [(7, text)], IDS, headings)
    assert [(r["id"], r["quote"]) for r in kept] == [
        ("Model Use", "Effective use depends on limits. Use enables assessment.")]
    assert any("trimmed" in n for n in notes)
    assert any(n.startswith("Aggregate risk: rejected, anchor") for n in notes)
    assert any(n.startswith("Effective use: rejected, anchor") for n in notes)


@pytest.mark.parametrize("rid, ok", [
    ("Principle 2.1", True), ("Article 9", True), ("VI", True), ("Conceptual Soundness", True),
    ("V. MODEL VALIDATION AND MONITORING", True), ("Model Validation and Monitoring", True),
    ("Principle 9.9", False), ("Model Validation", False), ("Ongoing monitoring plan", False),
])
def test_anchor_ok_with_parser_headings(rid, ok):
    text = ("Principle 2.1: track models. Article 9 Risk management. VI. GOVERNANCE "
            "V. MODEL VALIDATION AND MONITORING Conceptual Soundness ... an ongoing monitoring plan")
    headings = parse.heading_titles(["V. MODEL VALIDATION AND MONITORING", "Conceptual Soundness",
                                     "VI. GOVERNANCE", "Article 9 Risk management"])
    assert parse.anchor_ok(rid, text, headings) is ok


def test_text_pages_reads_form_feeds_and_markdown_headings():
    pages, headings = parse.text_pages("# Policy\n## 4.1 Inventory\nKeep one.\f\fPage two")
    assert [n for n, _ in pages] == [1, 3]
    assert headings == {1: ["Policy", "4.1 Inventory"]}


def test_merge_unions_controls_first_quote_wins():
    a = {"id": "X", "title": "t", "quote": "first", "page": 1, "controls": ["data.lineage"],
         "rationale": 'data.lineage: "traceable"'}
    b = {"id": "X", "title": "t", "quote": "second", "page": 2, "controls": ["data.quality"],
         "rationale": 'data.quality: "accurate"'}
    [m] = parse.merge([a, b])
    assert m["quote"] == "first" and m["controls"] == ["data.lineage", "data.quality"]
    assert m["rationale"] == 'data.lineage: "traceable"; data.quality: "accurate"'


def test_parse_json_tolerates_fences():
    assert parse.parse_json('Here:\n```json\n{"requirements": []}\n```') == {"requirements": []}
    with pytest.raises(ValueError):
        parse.parse_json("no json here")


def test_request_forces_the_tool_and_response_reads_its_arguments():
    body = parse.request_body("sys", "usr")
    assert body["tool_choice"]["function"]["name"] == parse.TOOL_NAME
    assert body["tools"][0]["function"]["parameters"] is parse.RESPONSE_SCHEMA
    args = '{"requirements": []}'
    call = {"function": {"name": parse.TOOL_NAME, "arguments": args}}
    assert parse.response_text({"choices": [{"message": {"tool_calls": [call]}}]}) == args
    assert parse.response_text({"choices": [{"message": {"content": "x"}}]}) == "x"


def test_parse_json_repairs_unescaped_quotes_inside_strings():
    raw = ('{"requirements": [{"id": "III", "quote": "Sound practice involves "effective '
           'challenge," which refers to critique.", "page": 5, "controls": []}]}')
    [item] = parse.parse_json(raw)["requirements"]
    assert item["quote"] == 'Sound practice involves "effective challenge," which refers to critique.'
    assert item["page"] == 5
    inner = '[\n {\n  "id": "x",\n  "quote": "a "b" c",\n  "page": 1\n }\n]'
    assert parse.loads_lenient(inner)[0]["quote"] == 'a "b" c'


def test_framework_id_is_the_guideline_key_and_metadata_comes_from_the_catalog():
    name = "US_Fed_SR-26-2_Revised-MRM-Guidance_2026.pdf"
    assert parse.framework_id_for(name) == "US_Fed_SR-26-2_Revised-MRM-Guidance_2026"
    meta = parse.metadata_for(name)
    assert (meta["jurisdiction"], meta["issuer"]) == ("US", "Fed")
    with pytest.raises(ValueError):
        parse.framework_id_for("2024 policy.pdf")
    row = {"title": "SR 26-2", "regulator": "Federal Reserve", "jurisdiction": "United States",
           "effective": None}
    assert parse.catalog_metadata(row) == {"title": "SR 26-2", "issuer": "Federal Reserve",
                                           "jurisdiction": "United States"}
    assert parse.catalog_metadata(None) == {}


def test_parse_framework_end_to_end_with_fake_model():
    pages = [(1, "Table of contents"), (2, "Principle 1: Models must have an owner.")]
    responses = iter([json.dumps({"requirements": [
        {"id": "Principle 1", "title": "Ownership", "quote": "Models must have an owner.",
         "controls": [{"id": "governance.ownership", "evidence": "have an owner"}]},
        {"id": "Principle 1", "title": "Ownership", "quote": "Not in the text.", "controls": []},
    ]})])
    calls = []

    def complete(system, user):
        calls.append((system, user))
        return next(responses)

    doc, notes = parse.parse_framework("ZZ_Body_Policy_2026.pdf", pages, CONTROLS, complete,
                                       generated_by="agent:test")
    validate_framework(doc, IDS)
    assert doc["review"] == "draft" and doc["framework_id"] == "ZZ_Body_Policy_2026"
    assert [r["id"] for r in doc["requirements"]] == ["Principle 1"]
    assert doc["requirements"][0]["controls"] == ["governance.ownership"]
    assert len(notes) == 1 and "Principle 1: rejected, quote" in notes[0]
    system, user = calls[0]
    assert "governance.ownership" in user and "=== PAGE 2 ===" in user
    assert "character for character" in system


def test_parse_framework_accepts_json_encoded_requirements():
    item = {"id": "1", "title": "t", "quote": "Keep an inventory.",
            "controls": [{"id": "governance.inventory", "evidence": "an inventory"}]}
    reply = json.dumps({"requirements": json.dumps([item])})
    doc, notes = parse.parse_framework("X_Y_Z.pdf", [(1, "1. Keep an inventory.")], CONTROLS,
                                       lambda s, u: reply, generated_by="agent:test")
    assert [r["id"] for r in doc["requirements"]] == ["1"] and notes == []


def test_parse_framework_runs_chunks_concurrently_and_survives_a_failed_call():
    pages = [(1, "1. Keep an inventory. " + "x " * 10), (2, "2. Name an owner. " + "y " * 10)]

    def complete(system, user):
        if "=== PAGE 2 ===" in user:
            raise TimeoutError("endpoint timed out")
        return json.dumps({"requirements": [
            {"id": "1", "title": "t", "quote": "Keep an inventory.", "controls": []}]})

    doc, notes = parse.parse_framework("X_Y_Z.pdf", pages, CONTROLS, complete, "agent:test",
                                       max_workers=4, max_chunk_words=12)
    assert [r["id"] for r in doc["requirements"]] == ["1"]
    assert notes == ["chunk 1: model call failed (TimeoutError: endpoint timed out)"]


def test_parse_framework_notes_unparseable_chunks():
    doc, notes = parse.parse_framework("X_Y_Z.pdf", [(1, "text")], CONTROLS,
                                       lambda s, u: "sorry", generated_by="agent:test")
    assert doc["requirements"] == [] and "unparseable" in notes[0]
    with pytest.raises(ContractError):
        validate_framework(doc, IDS)


# --- evaluation ----------------------------------------------------------------------------------

def test_score_map_reports_recall_and_automated_misses():
    from osfi_mrm.frameworks.evaluate import score_map
    ref = {"requirements": [{"id": "A", "controls": ["governance.ownership", "data.quality"]},
                            {"id": "B", "controls": ["testing.monitoring"]}]}
    cand = {"requirements": [{"id": "A", "controls": ["data.quality", "fairness.bias"]},
                             {"id": "C", "controls": []}]}
    s = score_map(ref, cand, {"governance.ownership", "testing.monitoring"})
    assert s["requirement_recall"] == 0.5 and s["requirement_precision"] == 0.5
    assert s["control_recall"] == 0.5 and s["control_precision"] == 0.5
    assert s["automated_recall"] == 0.0
    assert s["missed_controls"] == {"A": ["governance.ownership"]}
    assert s["missing_requirements"] == ["B"] and s["extra_requirements"] == ["C"]


# --- store ---------------------------------------------------------------------------------------

def test_read_maps_reports_every_bad_file(tmp_path):
    (tmp_path / "ACME_Policy.yaml").write_text(yaml.safe_dump(_doc()))
    (tmp_path / "wrong_name.yaml").write_text(yaml.safe_dump(_doc()))
    (tmp_path / "broken.yaml").write_text("a: [unclosed")
    with pytest.raises(ContractError) as e:
        read_maps(tmp_path, IDS)
    joined = " ".join(e.value.errors)
    assert "wrong_name.yaml" in joined and "broken.yaml" in joined
    assert not any(m.startswith("ACME_Policy.yaml:") for m in e.value.errors)


def test_seed_overwrites_same_name_and_keeps_others(tmp_path):
    maps = tmp_path / "maps"
    maps.mkdir()
    (maps / "customer_policy.yaml").write_text("kept")
    (maps / f"{E23}.yaml").write_text("stale")
    copied = seed_maps(SEED, maps)
    assert f"{E23}.yaml" in copied
    assert (maps / "customer_policy.yaml").read_text() == "kept"
    assert (maps / f"{E23}.yaml").read_text() != "stale"


def test_requirement_rows_flatten_maps():
    ts = datetime(2026, 1, 1, tzinfo=UTC)
    [row] = requirement_rows([_doc(version=2027, review="approved", reviewed_by="a",
                                   reviewed_at="2026-12-05")], ts)
    assert row["framework_id"] == "ACME_Policy" and row["version"] == "2027"
    assert (row["reviewed_by"], row["reviewed_at"]) == ("a", "2026-12-05")
    assert row["controls"] == ["governance.inventory"] and row["loaded_at"] == ts


def test_control_status_joins_rules_findings_and_attestations():
    ddl = control_status_view_ddl("cat", "reg")
    assert "CREATE OR REPLACE VIEW cat.reg.control_status" in ddl
    assert "explode(controls)" in ddl and "rc.rule_id = g.rule_id" in ddl
    assert "status = 'active'" in ddl and "cat.reg.control_attestations" in ddl
    assert "valid_until >= current_date()" in ddl
    assert "a.model_key = '*'" in ddl  # institution-wide attestations apply to every model
    for state in ("'gap'", "'evidenced'", "'pending'"):
        assert state in ddl


def test_framework_status_rolls_up_control_status():
    ddl = framework_status_view_ddl("cat", "reg")
    assert "CREATE OR REPLACE VIEW cat.reg.framework_status" in ddl
    assert "cat.reg.control_status cs" in ddl
    for status in ("'unmapped'", "'gap'", "'pending'", "'evidenced'"):
        assert status in ddl
    assert "'manual'" not in ddl


def test_setup_creates_framework_objects_before_views():
    from osfi_mrm.config import Scope, Settings
    from osfi_mrm.registry.setup import setup_statements

    s = Settings("cat", "reg", "smp", (Scope("cat", "smp"),), "ep")
    stmts = setup_statements(s, None)
    idx = {k: next(i for i, t in enumerate(stmts) if k in t) for k in (
        "VOLUME IF NOT EXISTS cat.reg.frameworks", "TABLE IF NOT EXISTS cat.reg.controls",
        "VIEW cat.reg.framework_status", "COMMENT ON TABLE cat.reg.framework_status",
        "VIEW cat.reg.control_status")}
    assert idx["VIEW cat.reg.control_status"] < idx["VIEW cat.reg.framework_status"]
    assert idx["VOLUME IF NOT EXISTS cat.reg.frameworks"] < idx["VIEW cat.reg.framework_status"]
    assert idx["TABLE IF NOT EXISTS cat.reg.controls"] < idx["VIEW cat.reg.framework_status"]
    assert idx["VIEW cat.reg.framework_status"] < idx["COMMENT ON TABLE cat.reg.framework_status"]

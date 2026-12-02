"""The seeded Genie space payload (pure)."""

from __future__ import annotations

import re
from types import SimpleNamespace as NS

from osfi_mrm.registry.genie import (
    INSTRUCTIONS,
    JOINS,
    OPTIONAL_TABLES,
    SAMPLE_QUESTIONS,
    SNIPPETS,
    TABLES,
    build_serialized_space,
    space_tables,
)

HEX32 = re.compile(r"[0-9a-f]{32}")


def _space(tables=TABLES):
    return build_serialized_space("c", "r", list(tables), list(SAMPLE_QUESTIONS),
                                  example_model_key="c.s.pd_classifier")


def _instruction_items(space):
    ins = space["instructions"]
    items = ins.get("text_instructions", []) + ins.get("example_question_sqls", []) + \
        ins.get("join_specs", [])
    for sub in ins.get("sql_snippets", {}).values():
        items += sub
    return items


def test_full_space_has_every_table_sorted_and_within_limits():
    space = _space()
    idents = [t["identifier"] for t in space["data_sources"]["tables"]]
    assert idents == sorted(idents) and len(idents) == len(TABLES) <= 30
    assert all(i.startswith("c.r.") for i in idents)


def test_ids_are_32_hex_unique_and_arrays_sorted_by_id():
    space = _space()
    ins = space["instructions"]
    arrays = [space["config"]["sample_questions"], space["benchmarks"]["questions"],
              ins["text_instructions"], ins["example_question_sqls"], ins["join_specs"],
              *ins["sql_snippets"].values()]
    for arr in arrays:
        ids = [x["id"] for x in arr]
        assert ids == sorted(ids) and all(HEX32.fullmatch(i) for i in ids)
    questions = [q["id"] for q in space["config"]["sample_questions"]] + \
        [q["id"] for q in space["benchmarks"]["questions"]]
    assert len(questions) == len(set(questions))
    instruction_ids = [x["id"] for x in _instruction_items(space)]
    assert len(instruction_ids) == len(set(instruction_ids))


def test_seeded_content_counts_and_shapes():
    space = _space()
    ins = space["instructions"]
    assert len(ins["text_instructions"]) == 1
    assert ins["text_instructions"][0]["content"] == list(INSTRUCTIONS)
    assert len(ins["example_question_sqls"]) >= 6
    for ex in ins["example_question_sqls"]:
        assert isinstance(ex["question"], list) and isinstance(ex["sql"], list)
    assert len(ins["join_specs"]) == len(JOINS)
    assert sum(len(v) for v in ins["sql_snippets"].values()) == len(SNIPPETS)
    for q in space["benchmarks"]["questions"]:
        assert q["answer"][0]["format"] == "SQL" and isinstance(q["answer"][0]["content"], list)
        if not q["answer"][0]["content"]:
            assert q["evaluation_note"]  # agent-mode questions must carry grading guidance


def test_join_and_snippet_columns_are_qualified_by_table():
    space = _space()
    for j in space["instructions"]["join_specs"]:
        cond, rel = j["sql"]
        assert re.fullmatch(r"`(\w+)`\.`(\w+)` = `(\w+)`\.`(\w+)`", cond)
        left, right = cond.split(" = ")
        assert left.split(".")[0].strip("`") == j["left"]["alias"]
        assert right.split(".")[0].strip("`") == j["right"]["alias"]
        assert re.fullmatch(r"--rt=FROM_RELATIONSHIP_TYPE_(ONE|MANY)_TO_(ONE|MANY)--", rel)
    for kind, items in space["instructions"]["sql_snippets"].items():
        for it in items:
            sql = it["sql"][0]
            # every identifier that looks like a column is prefixed by a table name
            refs = re.findall(r"\b([a-z_]+)\.([a-z_]+)\b", sql)
            assert refs and all(t in TABLES for t, _ in refs), (kind, sql)
            if kind in ("measures", "expressions"):
                assert it["alias"] and it["display_name"]


def test_items_that_need_a_missing_table_are_dropped():
    tables = [t for t in TABLES if t not in OPTIONAL_TABLES]
    space = _space(tables)
    assert not any("guideline_catalog" in t["identifier"] for t in space["data_sources"]["tables"])
    assert not any("guideline_catalog" in j["right"]["identifier"]
                   for j in space["instructions"]["join_specs"])
    assert not any("guideline_catalog" in ex["sql"][0]
                   for ex in space["instructions"]["example_question_sqls"])
    minimal = build_serialized_space("c", "r", ["model_inventory"], [])
    assert "config" not in minimal and "benchmarks" not in minimal
    assert minimal["instructions"]["text_instructions"]
    assert "example_question_sqls" not in minimal["instructions"]


def test_unseeded_space_is_only_tables_and_questions():
    space = build_serialized_space("c", "r", ["model_inventory"], ["q?"], seed=False)
    assert set(space) == {"version", "data_sources", "config"}


def test_instructions_are_regime_neutral():
    text = " ".join(INSTRUCTIONS)
    for regime in ("E-23", "OSFI", "SR 11-7", "SR 26-2", "PRA"):
        assert regime not in text
    assert "guideline_catalog" in text and "rule_catalog.guideline" in text


def test_ids_are_stable_across_builds():
    assert _space() == _space()


def test_space_tables_includes_optional_tables_only_when_they_exist():
    def w(exists):
        return NS(tables=NS(exists=lambda name: NS(table_exists=exists)))

    assert "guideline_catalog" in space_tables(w(True), "c", "r")
    assert "guideline_catalog" not in space_tables(w(False), "c", "r")
    broken = NS(tables=NS(exists=lambda name: (_ for _ in ()).throw(RuntimeError("x"))))
    assert space_tables(broken, "c", "r") == [t for t in TABLES if t not in OPTIONAL_TABLES]

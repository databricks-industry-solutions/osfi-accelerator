"""Source provenance, bounded Excel parsing, and explicit candidate review contracts."""

from __future__ import annotations

import copy
import io
import json
from datetime import UTC, datetime

import pytest

from osfi_mrm import framework_import as frameworks
from osfi_mrm import guidelines
from osfi_mrm.rules.candidates import _EXAMPLE_RULE, candidate_rows
from osfi_mrm.rules.review import checked_rule, export_candidates, review_candidate

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def workbook_bytes(rows=None, *, headers=frameworks.HEADERS):
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Model controls"
    sheet.append(list(headers))
    for row in rows or [("R-1", "Record lineage.", "Owner records lineage.", "Data edge.")]:
        sheet.append(list(row))
    buffer = io.BytesIO()
    book.save(buffer)
    book.close()
    return buffer.getvalue()


def parse_workbook(content):
    return frameworks.excel_elements(
        content,
        guideline="Model_Policy_2026",
        source_path="/Volumes/c/r/guidelines/raw/Model_Policy_2026.xlsx",
        source_snapshot="/Volumes/c/r/guidelines/sources/Model_Policy_2026/source.xlsx",
        modified=NOW,
        now=NOW,
    )


def test_excel_rows_keep_source_identity_and_use_cell_citations():
    content = workbook_bytes()
    elements = parse_workbook(content)
    assert [e["element_type"] for e in elements] == ["section_header", "paragraph"]
    assert "R-1" in elements[0]["content"]
    assert "Owner records lineage." in elements[1]["content"]
    assert [e["element_id"] for e in elements] == [0, 1]
    for element in elements:
        assert element["source_sha256"] == frameworks.source_hash(content)
        assert element["source_locator"] == "Model controls!A2,B2,C2,D2"
        assert element["source_modified"] == NOW
        assert all(element[key] is None for key in ("page_id", "x1", "y1", "x2", "y2", "image_uri"))


def test_reordered_excel_headers_preserve_meaning_and_addresses():
    content = workbook_bytes(
        [("R-9", "A signed report.", "Reviewer signs.", "Review independently.")],
        headers=("requirement_id", "evidence", "control", "requirement"),
    )
    element = parse_workbook(content)[1]
    assert "requirement: Review independently." in element["content"]
    assert "evidence: A signed report." in element["content"]
    assert element["source_locator"] == "Model controls!A2,D2,C2,B2"


@pytest.mark.parametrize("row, message", [
    (("R-1", "=1+1", "Record lineage.", "Dataset."), "Formula"),
    (("R-1", "Record lineage.", "", "Dataset."), "text characters"),
    (("R-1", "x" * 4001, "Record lineage.", "Dataset."), "text characters"),
])
def test_excel_rejects_formulas_missing_fields_and_oversized_cells(row, message):
    with pytest.raises(ValueError, match=message):
        parse_workbook(workbook_bytes([row]))


def test_excel_requires_unambiguous_headers():
    content = workbook_bytes(headers=("requirement_id", "requirement", "control", "control"))
    with pytest.raises(ValueError, match="unique headers"):
        parse_workbook(content)


def test_excel_bounds_requirement_count_before_expanding_rows(monkeypatch):
    content = workbook_bytes([
        ("R-1", "First requirement.", "First control.", "First record."),
        ("R-2", "Second requirement.", "Second control.", "Second record."),
    ])
    monkeypatch.setattr(frameworks, "MAX_ROWS", 1)
    with pytest.raises(ValueError, match="rows"):
        parse_workbook(content)


def test_excel_rejects_corrupt_archive_with_actionable_error():
    pytest.importorskip("openpyxl")
    with pytest.raises(ValueError, match="valid macro-free"):
        parse_workbook(b"not a workbook")


def test_framework_keys_and_provenance_upgrade_are_explicit():
    assert guidelines.guideline_key("Model_Policy_2026.xlsx") == "Model_Policy_2026"
    assert guidelines.guideline_key("Model_Policy_2026.pdf") == "Model_Policy_2026"
    assert guidelines.guideline_key("Model_Policy_2026.xls") is None
    fields = {"source_sha256", "source_locator", "source_snapshot"}
    assert guidelines.source_column_migrations("c", "r", fields) == []
    migration = guidelines.source_column_migrations("c", "r", {"source_sha256"})
    assert len(migration) == 1
    assert "source_locator STRING" in migration[0]
    assert "source_sha256 STRING" not in migration[0]


def candidate():
    rule = {**copy.deepcopy(_EXAMPLE_RULE), "id": "example.data.lineage"}
    source = {
        "element_id": 1, "content": "Record training-data lineage for every model.",
        "page_id": None, "source_locator": "Controls!A2:D2",
        "source_sha256": frameworks.source_hash(b"retained source bytes"),
        "source_snapshot": "/Volumes/c/r/guidelines/sources/Model_Policy_2026/source.xlsx",
    }
    return candidate_rows(
        {"rules": [rule]}, pack="example",
        guideline="Model_Policy_2026", section="1", element_ids=[1],
        proposed_by="proposal-agent", records=[], source_elements=[source], now=NOW,
    )[0]


class ReviewStore:
    def __init__(self, row):
        self.row = copy.deepcopy(row)
        self.interfere = False

    def run(self, statement, params):
        if statement.startswith("UPDATE"):
            if self.interfere:
                self.row.update(status="rejected", rule_json="a concurrent decision")
            elif self.row["status"] == "proposed" and self.row["rule_json"] == params["expected"]:
                self.row.update(status=params["decision"], rule_json=params["reviewed_json"],
                                reviewed_by="authenticated-reviewer", reviewed_at=NOW)
            return []
        return [copy.deepcopy(self.row)]


def test_review_keeps_immutable_source_and_requires_separate_publication():
    row = candidate()
    store = ReviewStore(row)
    result = review_candidate(store, {}, row["candidate_id"], "accepted", "Source and cases reviewed.")
    assert result["reviewed_by"] == "authenticated-reviewer"
    exported = export_candidates(store, {}, row["guideline"])
    assert "status: proposed" in exported
    assert "source_snapshots:" in exported
    assert "Source and cases reviewed." in exported
    assert frameworks.source_hash(b"retained source bytes") in exported
    with pytest.raises(ValueError, match="reviewed candidates remain immutable"):
        review_candidate(store, {}, row["candidate_id"], "rejected", "A later different decision.")


def test_acceptance_requires_versioned_source_but_rejection_remains_possible():
    row = candidate()
    rule = json.loads(row["rule_json"])
    del rule["citation"]["source_snapshots"]
    row["rule_json"] = json.dumps(rule)
    with pytest.raises(ValueError, match="immutable source"):
        checked_rule(row)
    result = review_candidate(ReviewStore(row), {}, row["candidate_id"], "rejected",
                              "Source evidence needs a versioned reload.")
    assert result["status"] == "rejected"


def test_review_detects_concurrent_change():
    row = candidate()
    store = ReviewStore(row)
    store.interfere = True
    with pytest.raises(RuntimeError, match="Concurrent candidate review"):
        review_candidate(store, {}, row["candidate_id"], "accepted", "Source and cases reviewed.")


def test_workbook_requirements_form_separate_framework_excerpts():
    from osfi_mrm.frameworks.extract import group_elements

    pages, headings = group_elements([
        (None, "section_header", "Controls row 2: R-1"),
        (None, "paragraph", "Record lineage before review."),
        (None, "section_header", "Controls row 3: R-2"),
        (None, "paragraph", "Monitor performance after deployment."),
    ])
    assert pages == [
        (1, "Controls row 2: R-1\nRecord lineage before review."),
        (2, "Controls row 3: R-2\nMonitor performance after deployment."),
    ]
    assert headings == {1: ["Controls row 2: R-1"], 2: ["Controls row 3: R-2"]}
    assert group_elements([(0, "paragraph", "PDF first page"), (1, "paragraph", "PDF second page")])[0] == [
        (1, "PDF first page"), (2, "PDF second page")
    ]

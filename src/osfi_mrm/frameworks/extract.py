"""(pages, headings) for the parse agent, from the parsed guideline corpus.

``guideline_elements`` (written by the load-guidelines job with ``ai_parse_document``) holds every
element of every guideline with its 0-based page and type. Page headers, footers and page numbers
are dropped; section headers and titles become headings, which the agent's ids must come from.
"""

from __future__ import annotations

from osfi_mrm.frameworks.parse import Headings, Pages

_SKIP = ("page_header", "page_footer", "page_number")
_HEADINGS = ("section_header", "title")

ELEMENTS_SQL = """SELECT page_id, element_type, content FROM {table}
WHERE guideline = :guideline ORDER BY element_id"""


def group_elements(rows) -> tuple[Pages, Headings]:
    """Group ai_parse_document elements ``(page_id, type, content)`` (0-based pages, in element
    order) into 1-based pages and per-page headings. Workbook requirement rows
    (page_id=None) become logical excerpts, each beginning at its section header."""
    pages: dict[int, list[str]] = {}
    workbook_excerpt = 0
    headings: Headings = {}
    for page_id, kind, content in rows:
        if content is None or kind in _SKIP:
            continue
        if page_id is None:
            # Workbook sources have no physical pages. Keep each requirement row as a
            # separate excerpt so page-aligned chunking still bounds agent input.
            if kind in _HEADINGS:
                workbook_excerpt += 1
            n = max(workbook_excerpt, 1)
        else:
            n = page_id + 1
        pages.setdefault(n, []).append(content)
        if kind in _HEADINGS:
            headings.setdefault(n, []).append(" ".join(content.split()))
    return [(n, "\n".join(parts)) for n, parts in sorted(pages.items())], headings


def corpus_pages(spark, elements_table: str, guideline: str) -> tuple[Pages, Headings]:
    """(pages, headings) of one guideline from ``guideline_elements``."""
    rows = spark.sql(ELEMENTS_SQL.format(table=elements_table),
                     args={"guideline": guideline}).collect()
    return group_elements((r.page_id, r.element_type, r.content) for r in rows)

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
    order) into 1-based pages and per-page headings."""
    pages: dict[int, list[str]] = {}
    headings: Headings = {}
    for page_id, kind, content in rows:
        if content is None or kind in _SKIP:
            continue
        n = (page_id or 0) + 1
        pages.setdefault(n, []).append(content)
        if kind in _HEADINGS:
            headings.setdefault(n, []).append(" ".join(content.split()))
    return [(n, "\n".join(parts)) for n, parts in sorted(pages.items())], headings


def corpus_pages(spark, elements_table: str, guideline: str) -> tuple[Pages, Headings]:
    """(pages, headings) of one guideline from ``guideline_elements``."""
    rows = spark.sql(ELEMENTS_SQL.format(table=elements_table),
                     args={"guideline": guideline}).collect()
    return group_elements((r.page_id, r.element_type, r.content) for r in rows)

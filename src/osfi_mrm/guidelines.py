"""The guideline corpus: PDFs and a catalog → elements with page images, sections, UC functions.

Guideline PDFs live in ``/Volumes/<catalog>/<registry_schema>/guidelines/raw/``. The file name
without ``.pdf`` is the ``guideline`` key (for example
``CA_OSFI_E-23_Model-Risk-Management_2027``), shared by the catalog (``guidelines/MANIFEST.md``),
the rule packs and the pre-validation results.

``ai_parse_document`` extracts every element with its page, its bounding box and a rendered image
of its page (written under ``guidelines/images/``). The bounding box is in that image's pixel space,
so the app highlights a citation by drawing the box on the image. A running count of section
headers assigns each element to a section. Only new or changed PDFs are parsed on a re-run.

The UC functions are the contract the pre-validation agent and the propose-rules job read through:
``list_guidelines()``, ``get_guideline_sections(guideline_name)`` and
``get_guideline_section(guideline_name, section)``.
"""

from __future__ import annotations

import re

VOLUME = "guidelines"
CATALOG_COLUMNS = (
    "guideline",
    "title",
    "regulator",
    "jurisdiction",
    "published",
    "effective",
    "status",
    "supersedes",
    "source",
)
_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,120}$")


def volume_dir(catalog: str, schema: str, sub: str) -> str:
    return f"/Volumes/{catalog}/{schema}/{VOLUME}/{sub}/"


def raw_dir(catalog: str, schema: str) -> str:
    return volume_dir(catalog, schema, "raw")


def guideline_key(file_name: str) -> str | None:
    """The framework key for a PDF/XLSX file name, or None for an unusable name."""
    if not file_name.lower().endswith((".pdf", ".xlsx")):
        return None
    key = file_name.rsplit(".", 1)[0]
    return key if _KEY.fullmatch(key) else None


def parse_manifest(text: str) -> list[dict]:
    """Rows of the catalog table in ``guidelines/MANIFEST.md`` (blank cells become None)."""
    rows = []
    for line in (text or "").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if (
            len(cells) != len(CATALOG_COLUMNS)
            or cells[0] in ("guideline", "")
            or set(cells[0]) <= {"-", ":"}
        ):
            continue
        if not _KEY.fullmatch(cells[0]):
            continue
        rows.append({c: (v or None) for c, v in zip(CATALOG_COLUMNS, cells, strict=True)})
    return rows


def table_ddl(catalog: str, schema: str) -> list[str]:
    r = f"{catalog}.{schema}"
    return [
        f"CREATE VOLUME IF NOT EXISTS {r}.{VOLUME}",
        f"""CREATE TABLE IF NOT EXISTS {r}.guideline_elements (
    guideline STRING, element_id INT, element_type STRING, content STRING, page_id INT,
    x1 INT, y1 INT, x2 INT, y2 INT, image_uri STRING, source_path STRING,
    source_modified TIMESTAMP, parsed_at TIMESTAMP,
    source_sha256 STRING, source_locator STRING, source_snapshot STRING
) USING DELTA""",
        f"""CREATE TABLE IF NOT EXISTS {r}.guideline_catalog (
    guideline STRING, title STRING, regulator STRING, jurisdiction STRING, published STRING,
    effective STRING, status STRING, supersedes STRING, source STRING, loaded BOOLEAN,
    updated_at TIMESTAMP
) USING DELTA""",
    ]


def source_column_migrations(catalog: str, schema: str, existing: set[str]) -> list[str]:
    """Add provenance columns to a corpus created before PDF/Excel source versioning."""
    missing = [
        name
        for name in ("source_sha256", "source_locator", "source_snapshot")
        if name not in existing
    ]
    return (
        [
            (
                f"ALTER TABLE {catalog}.{schema}.guideline_elements ADD COLUMNS "
                f"({', '.join(name + ' STRING' for name in missing)})"
            )
        ]
        if missing
        else []
    )


def parse_statement(
    catalog: str, schema: str, file_name: str, source_sha256: str | None = None
) -> str:
    """Parse ONE PDF in the raw folder into element rows (bind ``:modified``, the file's
    modification time). The file name must be a valid guideline key + ``.pdf``; it is checked here
    because ``read_files`` takes a literal path."""
    key = guideline_key(file_name)
    if key is None or not file_name.lower().endswith(".pdf"):
        raise ValueError(f"not a guideline PDF name: {file_name!r}")
    if source_sha256 is not None and not re.fullmatch(r"[a-f0-9]{64}", source_sha256):
        raise ValueError("source_sha256 must be a lowercase SHA256 digest")
    images = volume_dir(catalog, schema, "images")
    path = raw_dir(catalog, schema) + file_name
    snapshot = path
    if source_sha256:
        snapshot = volume_dir(catalog, schema, "sources") + f"{key}/{source_sha256}.pdf"
        images += f"{key}/{source_sha256}/"
    digest = f"'{source_sha256}'" if source_sha256 else "CAST(NULL AS STRING)"
    return f"""
WITH parsed AS (
  SELECT ai_parse_document(content, map('version', '2.0', 'imageOutputPath', '{images}')) AS doc
  FROM read_files('{snapshot}', format => 'binaryFile')
),
pages AS (
  SELECT try_cast(p:id AS INT) AS page_id,
         regexp_replace(try_cast(p:image_uri AS STRING), '^([a-zA-Z][a-zA-Z0-9+.-]*:)?/+', '/')
           AS image_uri
  FROM parsed LATERAL VIEW explode(try_cast(doc:document:pages AS ARRAY<VARIANT>)) t AS p
),
elements AS (
  SELECT explode(try_cast(doc:document:elements AS ARRAY<VARIANT>)) AS e FROM parsed
)
SELECT
  '{key}' AS guideline,
  try_cast(e:id AS INT) AS element_id,
  try_cast(e:type AS STRING) AS element_type,
  try_cast(e:content AS STRING) AS content,
  try_cast(e:bbox[0]:page_id AS INT) AS page_id,
  try_cast(e:bbox[0]:coord[0] AS INT) AS x1,
  try_cast(e:bbox[0]:coord[1] AS INT) AS y1,
  try_cast(e:bbox[0]:coord[2] AS INT) AS x2,
  try_cast(e:bbox[0]:coord[3] AS INT) AS y2,
  pg.image_uri,
  '{path}' AS source_path,
  CAST(:modified AS TIMESTAMP) AS source_modified,
  current_timestamp() AS parsed_at,
  {digest} AS source_sha256,
  concat('page ', coalesce(CAST(e:bbox[0]:page_id AS STRING), 'unknown'),
         ' element ', coalesce(CAST(e:id AS STRING), 'unknown'))
    AS source_locator,
  '{snapshot}' AS source_snapshot
FROM elements
LEFT JOIN pages pg ON pg.page_id = try_cast(e:bbox[0]:page_id AS INT)"""


def derived_statements(catalog: str, schema: str) -> list[str]:
    """Rebuild the section index and (re)create the UC functions. Cheap: no parsing."""
    r = f"{catalog}.{schema}"
    return [
        f"""CREATE OR REPLACE TABLE {r}.guideline_sections AS
WITH ordered AS (
  SELECT guideline, element_id, element_type, content, page_id,
    SUM(CASE WHEN element_type IN ('section_header', 'title') THEN 1 ELSE 0 END)
      OVER (PARTITION BY guideline ORDER BY element_id
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS section_id
  FROM {r}.guideline_elements
  WHERE content IS NOT NULL AND content != ''
),
titles AS (
  SELECT guideline, section_id,
         regexp_replace(min_by(content, element_id), '<[^>]+>', '') AS section_title,
         min_by(page_id, element_id) AS section_page
  FROM ordered WHERE element_type IN ('section_header', 'title')
  GROUP BY guideline, section_id
),
bounds AS (
  SELECT guideline, section_id, min(element_id) AS first_element_id,
         max(element_id) AS last_element_id, count(*) AS n_elements
  FROM ordered GROUP BY guideline, section_id
)
SELECT b.guideline, b.section_id, t.section_title, t.section_page,
       b.first_element_id, b.last_element_id, b.n_elements
FROM bounds b LEFT JOIN titles t USING (guideline, section_id)""",
        f"""CREATE OR REPLACE FUNCTION {r}.list_guidelines()
RETURNS TABLE (guideline_name STRING, title STRING, regulator STRING, jurisdiction STRING,
               status STRING, n_sections INT, n_elements INT)
COMMENT 'Guidelines loaded in the parsed corpus, with catalog details and section and element counts. Use an exact guideline_name from here.'
RETURN
  SELECT s.guideline, c.title, c.regulator, c.jurisdiction, c.status,
         CAST(count(*) AS INT), CAST(sum(s.n_elements) AS INT)
  FROM {r}.guideline_sections s
  LEFT JOIN {r}.guideline_catalog c ON c.guideline = s.guideline
  WHERE s.section_title IS NOT NULL
  GROUP BY s.guideline, c.title, c.regulator, c.jurisdiction, c.status""",
        f"""CREATE OR REPLACE FUNCTION {r}.get_guideline_sections(guideline_name STRING)
RETURNS TABLE (section_id INT, section_title STRING, page_id INT, n_elements INT)
COMMENT 'Table of contents of one guideline: one row per section with its title, page and size.'
RETURN
  SELECT CAST(section_id AS INT), section_title, section_page, CAST(n_elements AS INT)
  FROM {r}.guideline_sections
  WHERE guideline = guideline_name AND section_title IS NOT NULL
  ORDER BY section_id""",
        f"""CREATE OR REPLACE FUNCTION {r}.get_guideline_section(guideline_name STRING, section INT)
RETURNS TABLE (element_id INT, content STRING, page_id INT, source_sha256 STRING,
               source_locator STRING, source_snapshot STRING)
COMMENT 'The text of one guideline section. element_id and page_id locate each passage in the source PDF for citation.'
RETURN
  SELECT g.element_id, g.content, g.page_id, g.source_sha256, g.source_locator, g.source_snapshot
  FROM {r}.guideline_elements g
  JOIN {r}.guideline_sections s
    ON g.guideline = s.guideline
   AND g.element_id BETWEEN s.first_element_id AND s.last_element_id
  WHERE s.guideline = guideline_name AND s.section_id = section
    AND coalesce(g.element_type, '') NOT IN ('page_header', 'page_footer', 'page_number', 'figure')
    AND g.content IS NOT NULL AND g.content != ''
  ORDER BY g.element_id""",
    ]

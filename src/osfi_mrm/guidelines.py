"""The parsed guideline corpus: PDFs in a volume → elements, sections and UC table functions.

Guideline PDFs go in ``/Volumes/<catalog>/<registry_schema>/guidelines/raw/``. The file name
without its extension is the ``guideline_name`` (for example
``CA_OSFI_E-23_Model-Risk-Management_2027.pdf``), and it should match a rule pack's ``guideline``.
``ai_parse_document`` extracts every element with its page; a running count of section headers
assigns each element to a section.

The functions are the contract the propose-rules job and the pre-validation agent read through:
``list_guidelines()``, ``get_guideline_sections(guideline_name)`` and
``get_guideline_section(guideline_name, section)``.
"""

from __future__ import annotations

VOLUME = "guidelines"


def raw_dir(catalog: str, schema: str) -> str:
    return f"/Volumes/{catalog}/{schema}/{VOLUME}/raw/"


def corpus_statements(catalog: str, schema: str) -> list[str]:
    """Idempotent SQL that (re)builds the corpus from every PDF in the raw folder."""
    r = f"{catalog}.{schema}"
    return [
        f"CREATE VOLUME IF NOT EXISTS {r}.{VOLUME}",
        f"""CREATE OR REPLACE TABLE {r}.guideline_elements AS
WITH parsed AS (
  SELECT
    regexp_replace(element_at(split(path, '/'), -1), '\\\\.[^.]+$', '') AS guideline,
    ai_parse_document(content, map('version', '2.0')) AS doc
  FROM read_files('{raw_dir(catalog, schema)}', format => 'binaryFile')
  WHERE lower(path) LIKE '%.pdf'
),
exploded AS (
  SELECT guideline, explode(try_cast(doc:document:elements AS ARRAY<VARIANT>)) AS e FROM parsed
)
SELECT
  guideline,
  try_cast(e:id AS INT) AS element_id,
  try_cast(e:type AS STRING) AS element_type,
  try_cast(e:content AS STRING) AS content,
  try_cast(e:bbox[0]:page_id AS INT) AS page_id
FROM exploded""",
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
  SELECT guideline, section_id, min_by(content, element_id) AS section_title,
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
RETURNS TABLE (guideline_name STRING, n_sections INT, n_elements INT)
COMMENT 'Guidelines in the parsed corpus, with their section and element counts. Use an exact guideline_name from here.'
RETURN
  SELECT s.guideline, CAST(count(*) AS INT), CAST(sum(s.n_elements) AS INT)
  FROM {r}.guideline_sections s
  WHERE s.section_title IS NOT NULL
  GROUP BY s.guideline""",
        f"""CREATE OR REPLACE FUNCTION {r}.get_guideline_sections(guideline_name STRING)
RETURNS TABLE (section_id INT, section_title STRING, page_id INT, n_elements INT)
COMMENT 'Table of contents of one guideline: one row per section with its title, page and size.'
RETURN
  SELECT CAST(section_id AS INT), section_title, section_page, CAST(n_elements AS INT)
  FROM {r}.guideline_sections
  WHERE guideline = guideline_name AND section_title IS NOT NULL
  ORDER BY section_id""",
        f"""CREATE OR REPLACE FUNCTION {r}.get_guideline_section(guideline_name STRING, section INT)
RETURNS TABLE (element_id INT, content STRING, page_id INT)
COMMENT 'The text of one guideline section. element_id and page_id locate each passage in the source PDF for citation.'
RETURN
  SELECT g.element_id, g.content, g.page_id
  FROM {r}.guideline_elements g
  JOIN {r}.guideline_sections s
    ON g.guideline = s.guideline
   AND g.element_id BETWEEN s.first_element_id AND s.last_element_id
  WHERE s.guideline = guideline_name AND s.section_id = section
    AND coalesce(g.element_type, '') NOT IN ('page_header', 'page_footer', 'page_number', 'figure')
    AND g.content IS NOT NULL AND g.content != ''
  ORDER BY g.element_id""",
    ]

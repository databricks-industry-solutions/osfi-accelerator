# Databricks notebook source
# MAGIC %md
# MAGIC # 10 · Load guidelines (catalog and parsed corpus)
# MAGIC
# MAGIC 1. Loads the guideline **catalog** from `guidelines/MANIFEST.md` into `guideline_catalog`.
# MAGIC 2. Copies any PDFs in the repo's `guidelines/pdfs/` folder into the `guidelines` volume
# MAGIC    (`/Volumes/<catalog>/<registry_schema>/guidelines/raw/`). You can also upload them there.
# MAGIC 3. Parses **new or changed** PDFs with `ai_parse_document` and literal XLSX requirements
# MAGIC    with the bounded Excel loader into `guideline_elements`. PDFs retain page images and
# MAGIC    bounding boxes; Excel rows retain worksheet/cell locations without synthetic images.
# MAGIC    Original source bytes remain in content-addressed archives and candidate citations
# MAGIC    retain source hashes and excerpts across later source replacements.
# MAGIC 4. Rebuilds `guideline_sections` and the functions `list_guidelines`,
# MAGIC    `get_guideline_sections` and `get_guideline_section`.
# MAGIC
# MAGIC Name each PDF/XLSX after its catalog key, for example
# MAGIC `CA_OSFI_E-23_Model-Risk-Management_2027.pdf`; use a new key for a new framework edition.

# COMMAND ----------

import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

from osfi_mrm.config import Settings, declare_widgets
from osfi_mrm.framework_import import MAX_BYTES, excel_elements, source_hash
from osfi_mrm.guidelines import (
    derived_statements,
    guideline_key,
    parse_manifest,
    parse_statement,
    raw_dir,
    source_column_migrations,
    table_ddl,
    volume_dir,
)

declare_widgets(dbutils)
settings = Settings.from_widgets(dbutils)
c, r = settings.catalog, settings.registry_schema
for stmt in table_ddl(c, r):
    spark.sql(stmt)
existing = {
    row["col_name"]
    for row in spark.sql(f"DESCRIBE TABLE {settings.registry}.guideline_elements").collect()
}
for stmt in source_column_migrations(c, r, existing):
    spark.sql(stmt)
raw = raw_dir(c, r)
os.makedirs(raw, exist_ok=True)
os.makedirs(volume_dir(c, r, "images"), exist_ok=True)

repo = Path(os.getcwd()).parent / "guidelines"
catalog_rows = (
    parse_manifest((repo / "MANIFEST.md").read_text()) if (repo / "MANIFEST.md").exists() else []
)
for pdf in sorted((repo / "pdfs").glob("*.pdf")) if (repo / "pdfs").exists() else []:
    if guideline_key(pdf.name) and not os.path.exists(raw + pdf.name):
        shutil.copy2(pdf, raw + pdf.name)
        print(f"copied {pdf.name} into the volume")

# COMMAND ----------


def modified(name):
    return datetime.fromtimestamp(os.path.getmtime(raw + name), tz=UTC)


files = {name: modified(name) for name in sorted(os.listdir(raw)) if guideline_key(name)}
keys = [guideline_key(name) for name in files]
if len(set(keys)) != len(keys):
    raise ValueError("A framework key may have only one PDF or XLSX source; use versioned keys")
skipped = sorted(
    n for n in os.listdir(raw) if n.lower().endswith((".pdf", ".xlsx")) and not guideline_key(n)
)
if skipped:
    print(f"WARNING: skipped PDFs whose names are not valid guideline keys: {skipped}")
table = f"{settings.registry}.guideline_elements"
parsed = {
    row["source_path"]: row["digest"]
    for row in spark.sql(
        f"SELECT source_path, max(source_sha256) AS digest FROM {table} GROUP BY source_path"
    ).collect()
}
for name, source_modified in files.items():
    key = guideline_key(name)
    is_excel = name.lower().endswith(".xlsx")
    limit = MAX_BYTES if is_excel else 100 * 1024 * 1024
    if not 0 < os.path.getsize(raw + name) <= limit:
        raise ValueError(
            f"{name}: source exceeds its {limit // (1024 * 1024)} MiB limit or is empty"
        )
    content = Path(raw + name).read_bytes()
    digest = source_hash(content)
    if parsed.get(raw + name) == digest:
        continue
    suffix = ".xlsx" if is_excel else ".pdf"
    snapshot = volume_dir(c, r, "sources") + f"{key}/{digest}{suffix}"
    Path(snapshot).parent.mkdir(parents=True, exist_ok=True)
    if not Path(snapshot).exists():
        with open(snapshot, "xb") as archive:
            archive.write(content)
    if source_hash(Path(snapshot).read_bytes()) != digest:
        raise ValueError(f"{key}: archived source hash does not match; refusing to overwrite")
    if is_excel:
        rows = excel_elements(
            content,
            guideline=key,
            source_path=raw + name,
            source_snapshot=snapshot,
            modified=source_modified,
        )
        frame = spark.createDataFrame(
            rows,
            schema=(
                "guideline STRING, element_id INT, element_type STRING, content STRING, page_id INT, "
                "x1 INT, y1 INT, x2 INT, y2 INT, image_uri STRING, source_path STRING, "
                "source_modified TIMESTAMP, parsed_at TIMESTAMP, source_sha256 STRING, "
                "source_locator STRING, source_snapshot STRING"
            ),
        )
    else:
        Path(volume_dir(c, r, "images") + f"{key}/{digest}").mkdir(parents=True, exist_ok=True)
        frame = spark.sql(
            parse_statement(c, r, name, digest), args={"modified": source_modified.isoformat()}
        )
    # Materialize before replacement; malformed/empty parses preserve the previous corpus.
    frame = frame.cache()
    try:
        if frame.count() == 0:
            raise ValueError(f"{key}: parser returned no elements; previous corpus remains intact")
        frame.write.mode("overwrite").option("replaceWhere", f"guideline = '{key}'").saveAsTable(
            table
        )
    finally:
        frame.unpersist()
    print(f"parsed {key} from immutable source {digest}")
gone = sorted({p for p in parsed if p.rsplit("/", 1)[-1] not in files})
for p in gone:  # a PDF removed from the volume leaves the corpus too
    spark.sql(f"DELETE FROM {table} WHERE source_path = :p", args={"p": p})

# COMMAND ----------

loaded = {guideline_key(n) for n in files}
known = {row["guideline"] for row in catalog_rows}
rows = [{**row, "loaded": row["guideline"] in loaded} for row in catalog_rows]
rows += [{"guideline": k, "status": "uncatalogued", "loaded": True} for k in sorted(loaded - known)]
now = datetime.now(UTC)
schema = (
    "guideline STRING, title STRING, regulator STRING, jurisdiction STRING, "
    "published STRING, effective STRING, status STRING, supersedes STRING, source STRING, "
    "loaded BOOLEAN, updated_at TIMESTAMP"
)
cols = [f.split()[0] for f in schema.split(", ")]
spark.createDataFrame(
    [{**{k: row.get(k) for k in cols}, "updated_at": now} for row in rows], schema=schema
).write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(
    f"{settings.registry}.guideline_catalog"
)
for stmt in derived_statements(c, r):
    spark.sql(stmt)
display(spark.sql(f"SELECT * FROM {settings.registry}.list_guidelines()"))

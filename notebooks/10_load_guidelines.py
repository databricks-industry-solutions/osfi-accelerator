# Databricks notebook source
# MAGIC %md
# MAGIC # 10 · Load guidelines (catalog and parsed corpus)
# MAGIC
# MAGIC 1. Loads the guideline **catalog** from `guidelines/MANIFEST.md` into `guideline_catalog`.
# MAGIC 2. Copies any PDFs in the repo's `guidelines/pdfs/` folder into the `guidelines` volume
# MAGIC    (`/Volumes/<catalog>/<registry_schema>/guidelines/raw/`). You can also upload them there.
# MAGIC 3. Parses **new or changed** PDFs with `ai_parse_document` into `guideline_elements`, with
# MAGIC    each element's page, bounding box and rendered page image (for citation highlighting).
# MAGIC 4. Rebuilds `guideline_sections` and the functions `list_guidelines`,
# MAGIC    `get_guideline_sections` and `get_guideline_section`.
# MAGIC
# MAGIC Name each PDF after its catalog key, for example
# MAGIC `CA_OSFI_E-23_Model-Risk-Management_2027.pdf`.

# COMMAND ----------

import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

from osfi_mrm.config import Settings, declare_widgets
from osfi_mrm.guidelines import (
    derived_statements,
    guideline_key,
    parse_manifest,
    parse_statement,
    raw_dir,
    table_ddl,
    volume_dir,
)

declare_widgets(dbutils)
settings = Settings.from_widgets(dbutils)
c, r = settings.catalog, settings.registry_schema
for stmt in table_ddl(c, r):
    spark.sql(stmt)
raw = raw_dir(c, r)
os.makedirs(raw, exist_ok=True)
os.makedirs(volume_dir(c, r, "images"), exist_ok=True)

repo = Path(os.getcwd()).parent / "guidelines"
catalog_rows = parse_manifest((repo / "MANIFEST.md").read_text()) if (repo / "MANIFEST.md").exists() else []
for pdf in sorted((repo / "pdfs").glob("*.pdf")) if (repo / "pdfs").exists() else []:
    if guideline_key(pdf.name) and not os.path.exists(raw + pdf.name):
        shutil.copy2(pdf, raw + pdf.name)
        print(f"copied {pdf.name} into the volume")

# COMMAND ----------

def modified(name):
    return datetime.fromtimestamp(os.path.getmtime(raw + name), tz=UTC)


files = {name: modified(name) for name in sorted(os.listdir(raw)) if guideline_key(name)}
skipped = sorted(n for n in os.listdir(raw) if n.lower().endswith(".pdf") and not guideline_key(n))
if skipped:
    print(f"WARNING: skipped PDFs whose names are not valid guideline keys: {skipped}")
table = f"{settings.registry}.guideline_elements"
parsed = {row["source_path"]: row["m"] for row in spark.sql(
    f"SELECT source_path, max(source_modified) AS m FROM {table} GROUP BY source_path").collect()}
todo = [n for n, m in files.items() if parsed.get(raw + n) is None or parsed[raw + n] < m]
print(f"{len(files)} PDF(s) in the volume; parsing {len(todo)} new or changed: {todo}")
for name in todo:
    key = guideline_key(name)
    spark.sql(f"DELETE FROM {table} WHERE guideline = :g", args={"g": key})
    spark.sql(parse_statement(c, r, name), args={"modified": files[name].isoformat()}) \
        .write.mode("append").saveAsTable(table)
    print(f"parsed {key}")
gone = sorted({p for p in parsed if p.rsplit("/", 1)[-1] not in files})
for p in gone:  # a PDF removed from the volume leaves the corpus too
    spark.sql(f"DELETE FROM {table} WHERE source_path = :p", args={"p": p})

# COMMAND ----------

loaded = {guideline_key(n) for n in files}
known = {row["guideline"] for row in catalog_rows}
rows = [{**row, "loaded": row["guideline"] in loaded} for row in catalog_rows]
rows += [{"guideline": k, "status": "uncatalogued", "loaded": True} for k in sorted(loaded - known)]
now = datetime.now(UTC)
schema = ("guideline STRING, title STRING, regulator STRING, jurisdiction STRING, "
          "published STRING, effective STRING, status STRING, supersedes STRING, source STRING, "
          "loaded BOOLEAN, updated_at TIMESTAMP")
cols = [f.split()[0] for f in schema.split(", ")]
spark.createDataFrame([{**{k: row.get(k) for k in cols}, "updated_at": now} for row in rows],
                      schema=schema).write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(
    f"{settings.registry}.guideline_catalog")
for stmt in derived_statements(c, r):
    spark.sql(stmt)
display(spark.sql(f"SELECT * FROM {settings.registry}.list_guidelines()"))

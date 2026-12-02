# Databricks notebook source
# MAGIC %md
# MAGIC # 10 · Load guidelines (parsed regulation corpus)
# MAGIC
# MAGIC Parses every guideline PDF in `/Volumes/<catalog>/<registry_schema>/guidelines/raw/` with
# MAGIC `ai_parse_document` into `guideline_elements` and `guideline_sections`, then creates the
# MAGIC table functions `list_guidelines`, `get_guideline_sections` and `get_guideline_section`
# MAGIC that the propose-rules job and the pre-validation agent read.
# MAGIC
# MAGIC Name each PDF after its guideline (for example
# MAGIC `CA_OSFI_E-23_Model-Risk-Management_2027.pdf`); that name is the `guideline_name` and
# MAGIC should match the rule pack's `guideline`. The corpus is rebuilt from the folder on every
# MAGIC run.

# COMMAND ----------

import os

from osfi_mrm.config import Settings, declare_widgets
from osfi_mrm.guidelines import corpus_statements, raw_dir

declare_widgets(dbutils)
settings = Settings.from_widgets(dbutils)
stmts = corpus_statements(settings.catalog, settings.registry_schema)
spark.sql(stmts[0])  # the volume
folder = raw_dir(settings.catalog, settings.registry_schema)
os.makedirs(folder, exist_ok=True)
pdfs = sorted(f for f in os.listdir(folder) if f.lower().endswith(".pdf"))
print(f"{len(pdfs)} PDF(s) in {folder}: {pdfs}")
if not pdfs:
    dbutils.notebook.exit(f"No guideline PDFs in {folder}; upload them and re-run.")

# COMMAND ----------

for stmt in stmts[1:]:
    spark.sql(stmt)
display(spark.sql(f"SELECT * FROM {settings.registry}.list_guidelines()"))

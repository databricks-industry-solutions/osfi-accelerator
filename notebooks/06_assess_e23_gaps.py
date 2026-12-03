# Databricks notebook source
# MAGIC %md
# MAGIC # 06 · Assess OSFI E-23 evidence gaps
# MAGIC
# MAGIC Evaluates every model in the registry against the E-23 rule pack's eight evidence
# MAGIC dimensions (registration, deployment, ownership, model type, data lineage, monitoring,
# MAGIC evaluation evidence, documentation) with risk-proportional severity. Re-running is idempotent and a
# MAGIC gap that has been closed disappears.

# COMMAND ----------

from osfi_mrm.config import Settings, declare_widgets
from osfi_mrm.gaps.run import run_gap_analysis

declare_widgets(dbutils)
settings = Settings.from_widgets(dbutils)
print(f"{run_gap_analysis(spark, settings)} findings")

# COMMAND ----------

display(spark.sql(f"SELECT * FROM {settings.table('mrm_scorecard')} ORDER BY gap_count DESC"))

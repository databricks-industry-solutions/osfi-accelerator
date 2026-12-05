# Databricks notebook source
# MAGIC %md
# MAGIC # 13 · Load framework maps
# MAGIC
# MAGIC Validates every framework map in the `frameworks` volume (`maps/*.yaml`) against the
# MAGIC `osfi-mrm/framework@1` contract and the control catalog, then replaces the `controls`
# MAGIC and `framework_requirements` tables. Fails, listing every problem, if any map is invalid,
# MAGIC so a bad map never half-loads. The `control_status` and `framework_status` views pick up
# MAGIC the change at once; a snapshot of `control_status` is appended to
# MAGIC `control_status_history` so a later audit can ask what the status was on a given day.

# COMMAND ----------

from osfi_mrm.config import Settings, declare_widgets
from osfi_mrm.frameworks.store import load_frameworks

declare_widgets(dbutils)
settings = Settings.from_widgets(dbutils)
summary = load_frameworks(spark, settings)
print(summary)
if summary["drafts"]:
    print(f"WARNING: unreviewed draft maps loaded: {summary['drafts']}")

# COMMAND ----------

display(spark.sql(
    f"SELECT framework_id, review, count(*) AS requirements FROM "
    f"{settings.table('framework_requirements')} GROUP BY ALL ORDER BY framework_id"
))

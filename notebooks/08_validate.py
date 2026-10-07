# Databricks notebook source
# MAGIC %md
# MAGIC # 08 · Validate the registry
# MAGIC
# MAGIC Checks referential integrity across the registry, valid E-23 dimensions and
# MAGIC severities, scorecard completeness, and UC comments. When the bundled samples were
# MAGIC harvested it also checks that each governance archetype is represented. Fails the
# MAGIC job on any violation.

# COMMAND ----------

from osfi_mrm.config import Settings, declare_widgets
from osfi_mrm.validate import Check, check_registry, failures

declare_widgets(dbutils)
settings = Settings.from_widgets(dbutils)


def rows(table):
    return [r.asDict() for r in spark.table(settings.table(table)).collect()]


checks = check_registry(
    rows("model_inventory"), rows("lineage_edges"), rows("monitoring_snapshots"),
    rows("gap_findings"), spark.table(settings.table("mrm_scorecard")).count(),
    (settings.catalog, settings.samples_schema),
)
comment = spark.sql(f"DESCRIBE TABLE EXTENDED {settings.table('model_inventory')}") \
    .filter("col_name = 'Comment'").first()
checks.append(Check("registry: table comments present", bool(comment and comment["data_type"])))
display(spark.createDataFrame([c.__dict__ for c in checks]))

# COMMAND ----------

bad = failures(checks)
assert not bad, "Registry validation failed: " + "; ".join(f"{c.name} {c.detail}" for c in bad)

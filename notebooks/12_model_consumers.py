# Databricks notebook source
# MAGIC %md
# MAGIC # 12 · Who uses each model
# MAGIC
# MAGIC Rebuilds `model_consumers` from `system.serving.endpoint_usage`, `system.access.table_lineage`
# MAGIC and Delta Sharing (OSFI E-23 3.6, 1.1), and keeps one SQL alert per decommissioned model that
# MAGIC emails its users while they still use it. Needs SELECT on the system tables above.

# COMMAND ----------

from databricks.sdk import WorkspaceClient

from osfi_mrm.config import Settings, declare_widgets
from osfi_mrm.consumers import run_consumers

declare_widgets(dbutils)
dbutils.widgets.text("warehouse_id", "")
settings = Settings.from_widgets(dbutils)
print(run_consumers(spark, WorkspaceClient(), settings,
                    warehouse_id=dbutils.widgets.get("warehouse_id").strip() or None))

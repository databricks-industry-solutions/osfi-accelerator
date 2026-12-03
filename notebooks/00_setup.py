# Databricks notebook source
# MAGIC %md
# MAGIC # 00 · Setup the MRM registry
# MAGIC
# MAGIC Creates (idempotently) the registry and samples schemas, the five registry tables,
# MAGIC the `mrm_scorecard` view, the UC functions (sign-off, appetite and gap reads for Genie and MCP), and the UC comments
# MAGIC that ground Genie. When run by the install job it also grants the app's service
# MAGIC principal read access to the registry, and creates the "MRM Registry" Genie
# MAGIC space (the Genie API needs the tables to exist first, so it is not a bundle resource).

# COMMAND ----------

from databricks.sdk import WorkspaceClient

from osfi_mrm.config import Settings, declare_widgets
from osfi_mrm.registry.setup import run_setup

declare_widgets(dbutils)
dbutils.widgets.text("app_principal", "")
dbutils.widgets.text("warehouse_id", "")
settings = Settings.from_widgets(dbutils)
space_id = run_setup(
    spark,
    WorkspaceClient(),
    settings,
    dbutils.widgets.get("app_principal").strip() or None,
    dbutils.widgets.get("warehouse_id").strip() or None,
)
print(f"Genie space id: {space_id}")

# COMMAND ----------

display(spark.sql(f"SHOW TABLES IN {settings.registry}"))

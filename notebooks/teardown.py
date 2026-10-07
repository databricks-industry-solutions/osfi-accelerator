# Databricks notebook source
# MAGIC %md
# MAGIC # Teardown
# MAGIC
# MAGIC Deletes what the accelerator created at runtime — serving endpoints for models in the
# MAGIC registry and samples schemas, the Genie space setup recorded, data-quality monitors, experiments and monitoring
# MAGIC dashboards under the bundle folder — and (by default) drops both schemas. Run before
# MAGIC `databricks bundle destroy` (`scripts/cleanup.sh` does both). Only schemas created by
# MAGIC setup (marked `osfi_mrm.managed`) are ever touched; other schemas are skipped with a warning.

# COMMAND ----------

from databricks.sdk import WorkspaceClient

from osfi_mrm.config import Settings, declare_widgets
from osfi_mrm.teardown import run_teardown

declare_widgets(dbutils)
dbutils.widgets.text("workspace_dir", "")
dbutils.widgets.dropdown("drop_schemas", "true", ["true", "false"])
settings = Settings.from_widgets(dbutils)
print(run_teardown(WorkspaceClient(), spark, settings, dbutils.widgets.get("workspace_dir"),
                   dbutils.widgets.get("drop_schemas") == "true"))

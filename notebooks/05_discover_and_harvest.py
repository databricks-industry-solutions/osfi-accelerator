# Databricks notebook source
# MAGIC %md
# MAGIC # 05 · Discover and harvest governed models
# MAGIC
# MAGIC Resolves the discovery scopes (the bundle's `discovery_scopes` plus any added with
# MAGIC `manage_scope`), discovers every UC-registered model in scope and every experiment
# MAGIC opted in with `mrm_in_scope=true`, and harvests their native evidence — registry
# MAGIC metadata, lineage, serving, monitoring and evaluation — into the registry. Models that
# MAGIC disappeared from a scope (deleted, or tagged `mrm_exclude=true`) are pruned.

# COMMAND ----------

from datetime import UTC, datetime

from databricks.sdk import WorkspaceClient
from mlflow import MlflowClient

from osfi_mrm.config import Settings, declare_widgets
from osfi_mrm.refresh import run_refresh

declare_widgets(dbutils)
settings = Settings.from_widgets(dbutils)
summary = run_refresh(spark, MlflowClient(registry_uri="databricks-uc"), WorkspaceClient(),
                      settings, datetime.now(UTC).isoformat())
print(summary)

# COMMAND ----------

display(spark.table(settings.table("model_inventory")))

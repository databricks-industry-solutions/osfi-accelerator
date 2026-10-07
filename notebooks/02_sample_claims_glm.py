# Databricks notebook source
# MAGIC %md
# MAGIC # 02 · Sample: Claims frequency GLM (experiment-only)
# MAGIC
# MAGIC An actuarial team fits a Poisson GLM and tracks it in MLflow with lineage but has not
# MAGIC registered it - MRM must still inventory it (opted in with `mrm_in_scope`).

# COMMAND ----------

dbutils.widgets.text("catalog", "")
dbutils.widgets.text("samples_schema", "")
dbutils.widgets.text("workspace_dir", "")
from databricks.sdk import WorkspaceClient

from osfi_mrm.registry.ownership import require_managed_samples_schema

w = WorkspaceClient()
workspace_dir = dbutils.widgets.get("workspace_dir")
# Samples write only into the schema mrm_setup created and marked as accelerator-owned
# (validated identifiers; fails with "run the mrm_setup job first" otherwise).
catalog, schema = require_managed_samples_schema(
    w, dbutils.widgets.get("catalog"), dbutils.widgets.get("samples_schema"), workspace_dir
)
experiments = workspace_dir.removeprefix("/Workspace") + "/experiments"

# MLflow experiments live under the deployed bundle folder; make sure it exists.
w.workspace.mkdirs(experiments)

# COMMAND ----------

from claims_glm.synth import generate

generate(spark, catalog, schema)
display(spark.table(f"{catalog}.{schema}.claims_experience").limit(5))

# COMMAND ----------

import mlflow
from claims_glm.fit import fit_frequency_glm, log_glm_run

table = f"{catalog}.{schema}.claims_experience"
pdf = spark.table(table).toPandas()
res = fit_frequency_glm(pdf)
dataset = mlflow.data.from_spark(
    spark.table(table),
    table_name=table,
    name="claims_experience",
    targets="claim_count",
)
run_id = log_glm_run(res, pdf, dataset, f"{experiments}/claims_glm")
print("run_id:", run_id)

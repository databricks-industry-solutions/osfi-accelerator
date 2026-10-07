# Databricks notebook source
# MAGIC %md
# MAGIC # 03 · Sample: Economic capital simulation (model of models)
# MAGIC
# MAGIC A capital team scores claim severity with an upstream GLM, then runs a seeded Monte-Carlo
# MAGIC simulation registered as its own model with asserted upstream lineage and a label-less
# MAGIC output monitor.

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

from capital_sim.synth import generate

generate(spark, catalog, schema)
display(spark.table(f"{catalog}.{schema}.policies_features").limit(5))

# COMMAND ----------

from capital_sim.severity import register_and_score, train_severity

table = f"{catalog}.{schema}.policies_features"
scored_table = f"{catalog}.{schema}.severity_predictions"
pdf = spark.table(table).toPandas()
severity_model = train_severity(pdf)
register_and_score(
    severity_model, pdf, spark, f"{catalog}.{schema}.claim_severity", table,
    f"{experiments}/capital_sim_severity", scored_table,
)
print("severity model registered + scored ->", scored_table)

# COMMAND ----------

import os

import capital_sim
from capital_sim.register import run_and_register

outputs = f"{catalog}.{schema}.simulation_scenario_outputs"
upstream = f"models:/{catalog}.{schema}.claim_severity@champion"
pkg = os.path.dirname(capital_sim.__file__)

scored_pdf = spark.table(scored_table).toPandas()
run_id = run_and_register(
    spark,
    scored_pdf,
    os.path.join(pkg, "sim_model.py"),
    f"{catalog}.{schema}.capital_sim",
    upstream,
    scored_table,
    outputs,
    f"{experiments}/capital_sim",
)
print("sim run:", run_id)

# COMMAND ----------

from capital_sim.monitor import create_output_monitor
from credit_pd.monitor import create_monitor_tolerantly

create_monitor_tolerantly(
    lambda: create_output_monitor(
        outputs, f"{catalog}.{schema}", dbutils.widgets.get("workspace_dir") + "/monitoring/capital_sim"
    ),
    "simulation_scenario_outputs",
)

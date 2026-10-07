# Databricks notebook source
# MAGIC %md
# MAGIC # 01 · Sample: Credit default PD (registered, served, monitored)
# MAGIC
# MAGIC A retail-lending team trains an XGBoost PD classifier with data lineage, registers it to UC
# MAGIC with a champion alias, serves it with an AI Gateway inference table, and monitors a
# MAGIC batch-scored portfolio with labels.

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

from credit_pd.synth import generate

generate(spark, catalog, schema)
display(spark.table(f"{catalog}.{schema}.features_engineered").limit(5))

# COMMAND ----------

import mlflow
from credit_pd.features import FEATURE_COLUMNS, LABEL_COLUMN
from credit_pd.train import log_and_register, train_classifier

table = f"{catalog}.{schema}.features_engineered"
uc_model = f"{catalog}.{schema}.pd_classifier"

mlflow.set_experiment(f"{experiments}/credit_pd")

# Build the dataset object here where `spark` is available - needed for data lineage.
# mlflow.data.from_spark records the Delta table as a run input so the UC lineage graph
# shows features_engineered -> pd_classifier.
training_df = spark.table(table)
dataset = mlflow.data.from_spark(training_df, table_name=table, name="credit_pd_training")

pdf = training_df.toPandas()
X, y = pdf[FEATURE_COLUMNS], pdf[LABEL_COLUMN]
model = train_classifier(X, y)
version = log_and_register(model, X, y, uc_model, dataset)
print(f"Registered {uc_model} version {version} @champion")

# COMMAND ----------

from credit_pd.deploy import endpoint_name, ensure_endpoint, smoke_score
from credit_pd.features import FEATURE_COLUMNS
from databricks.sdk import WorkspaceClient
from mlflow import MlflowClient

w = WorkspaceClient()
uc_model = f"{catalog}.{schema}.pd_classifier"
champion = MlflowClient(registry_uri="databricks-uc").get_model_version_by_alias(uc_model, "champion")
endpoint = endpoint_name(catalog, schema)
ensure_endpoint(w, endpoint, uc_model, champion.version, catalog, schema)
sample = spark.table(f"{catalog}.{schema}.features_engineered").limit(20).toPandas()
print(smoke_score(w, endpoint, sample[FEATURE_COLUMNS].to_dict(orient="records")).predictions[:5])

# COMMAND ----------

from datetime import UTC, datetime

import mlflow
from credit_pd.monitor import create_inference_monitor, create_monitor_tolerantly
from credit_pd.scoring import score_frame

model = mlflow.pyfunc.load_model(f"models:/{uc_model}@champion")
pdf = spark.table(f"{catalog}.{schema}.features_engineered").toPandas()
scored = score_frame(model, pdf, champion.version, datetime.now(UTC))
spark.createDataFrame(scored).write.mode("overwrite").option("overwriteSchema", "true") \
    .saveAsTable(f"{catalog}.{schema}.pd_scored")

create_monitor_tolerantly(
    lambda: create_inference_monitor(
        table_name=f"{catalog}.{schema}.pd_scored",
        output_schema=f"{catalog}.{schema}",
        prediction_col="prediction",
        timestamp_col="scored_at",
        model_id_col="model_version",
        label_col="default_label",
        slicing_exprs=["credit_score <= 650", "credit_score > 650"],
        assets_dir=dbutils.widgets.get("workspace_dir") + "/monitoring/credit_pd",
    ),
    "pd_scored",
)

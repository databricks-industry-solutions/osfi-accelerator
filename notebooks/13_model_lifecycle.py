# Databricks notebook source
# MAGIC %md
# MAGIC # One model from development to monitored service
# MAGIC
# MAGIC Run **train**, **publish-evidence**, trusted app review/approval, **serve**, then **monitor**.
# MAGIC Training creates a candidate version and evaluation evidence. It does not move a
# MAGIC production alias or create an endpoint. Between train and serve, refresh the registry,
# MAGIC open the model in the app, and have independent reviewers and approvers record decisions.
# MAGIC See `docs/model-lifecycle.md` for the full walkthrough. All data is synthetic.

# COMMAND ----------

from databricks.sdk import WorkspaceClient

from osfi_mrm.config import Settings, declare_widgets
from osfi_mrm.registry.ownership import require_managed_samples_schema

declare_widgets(dbutils)
dbutils.widgets.text("workspace_dir", "")
dbutils.widgets.text("lifecycle_step", "")
dbutils.widgets.text("model_version", "")
settings = Settings.from_widgets(dbutils)
w = WorkspaceClient()
workspace_dir = dbutils.widgets.get("workspace_dir")
catalog, schema = require_managed_samples_schema(
    w, settings.catalog, settings.samples_schema, workspace_dir
)
step = dbutils.widgets.get("lifecycle_step").strip()
if step not in {"train", "publish-evidence", "serve", "monitor"}:
    raise ValueError("lifecycle_step must be train, publish-evidence, serve, or monitor")
version = dbutils.widgets.get("model_version").strip()
model_name = f"{catalog}.{schema}.pd_lifecycle"
features_table = f"{catalog}.{schema}.features_engineered"
scored_table = f"{catalog}.{schema}.lifecycle_scored"

# COMMAND ----------

# MAGIC %md
# MAGIC ## 1. Train, evaluate and register a candidate
# MAGIC
# MAGIC Training logs holdout AUC, KS, calibration, stability and illustrative fairness metrics,
# MAGIC dataset lineage, signature, artifacts, limitations and model documentation to MLflow.
# MAGIC The version enters the inventory as a candidate; registering it grants no approval.

# COMMAND ----------

import json

import mlflow
from credit_pd.evaluation import GROUP_COLUMN, evaluate, holdout_split
from credit_pd.features import FEATURE_COLUMNS, LABEL_COLUMN
from credit_pd.train import _DEFAULT_PARAMS, log_and_register, train_classifier
from mlflow import MlflowClient

mlflow.set_registry_uri("databricks-uc")
client = MlflowClient(registry_uri="databricks-uc")
if step == "train":
    from credit_pd.synth import generate

    experiments = workspace_dir.removeprefix("/Workspace") + "/experiments"
    w.workspace.mkdirs(experiments)
    mlflow.set_experiment(f"{experiments}/model_lifecycle")
    generate(spark, catalog, schema)
    frame = spark.table(features_table)
    pdf = frame.toPandas()
    x_train, x_holdout, y_train, y_holdout = holdout_split(
        pdf[[*FEATURE_COLUMNS, GROUP_COLUMN]], pdf[LABEL_COLUMN]
    )
    model = train_classifier(x_train, y_train)
    metrics = evaluate(model, x_train, y_train, x_holdout, y_holdout)
    dataset = mlflow.data.from_spark(frame, table_name=features_table, name="lifecycle_training")
    version = str(
        log_and_register(
            model,
            x_holdout,
            y_holdout,
            model_name,
            dataset,
            metrics=metrics,
            params=_DEFAULT_PARAMS,
            promote=False,
        )
    )
    client.set_registered_model_alias(model_name, "candidate", version)
    client.set_registered_model_tag(model_name, "mrm_use_case", "pd_lifecycle")
    client.set_registered_model_tag(model_name, "mrm_monitored_tables", scored_table)
    from hashlib import sha256

    from credit_pd.lifecycle import lifecycle_endpoint

    from osfi_mrm.evaluations import record_evaluation
    from osfi_mrm.model_classes import ModelIdentity, tag_registered_model

    registered = client.get_model_version(model_name, version)
    owner = w.registered_models.get(full_name=model_name).owner
    identity = ModelIdentity(model_name, version, "mlflow_ml", owner,
                             lifecycle_endpoint(catalog, schema))
    tag_registered_model(client, identity)
    thresholds = {"holdout_auc_min": 0.70, "holdout_ks_min": 0.30,
                  "psi_max_exclusive": 0.10, "calibration_gap_max": 0.02}
    passed = (metrics["holdout_auc"] >= thresholds["holdout_auc_min"]
              and metrics["holdout_ks"] >= thresholds["holdout_ks_min"]
              and metrics["psi_train_vs_holdout"] < thresholds["psi_max_exclusive"]
              and abs(metrics["holdout_mean_pd"] - metrics["holdout_default_rate"])
              <= thresholds["calibration_gap_max"])
    # Persist the exact holdout features and labels alongside its results for reproducibility.
    holdout = x_holdout.assign(default_label=y_holdout).to_json(orient="split")
    with mlflow.start_run(run_id=registered.run_id):
        mlflow.log_text(holdout, "evaluation/holdout.json")
        mlflow.log_dict(thresholds, "evaluation/thresholds.json")
    record_evaluation(
        spark, catalog, settings.registry_schema, identity=identity,
        run_id=registered.run_id,
        dataset_uri=f"runs:/{registered.run_id}/evaluation/holdout.json",
        dataset_digest=sha256(holdout.encode()).hexdigest(), metrics=metrics,
        artifacts=[f"runs:/{registered.run_id}/evaluation/metrics.json"],
        outcome="pass" if passed else "fail", evaluator="credit_pd.holdout.v1",
        thresholds=thresholds,
        notes="Synthetic holdout evaluation; illustrative fairness metric requires human review.",
    )
    print(
        json.dumps(
            {
                "model_key": model_name,
                "model_version": version,
                "metrics": metrics,
                "next": "publish-evidence with this model_version, refresh, Request review in the app",
            }
        )
    )

# COMMAND ----------

if step == "publish-evidence":
    from credit_pd.evidence_publisher import publish_sample_evidence
    from credit_pd.lifecycle import lifecycle_endpoint

    from osfi_mrm.model_classes import ModelIdentity

    experiments = workspace_dir.removeprefix("/Workspace") + "/experiments"
    w.workspace.mkdirs(experiments)
    mlflow.set_experiment(f"{experiments}/model_lifecycle")
    registered = client.get_model_version(model_name, version)
    identity = ModelIdentity(
        model_name, str(registered.version), "mlflow_ml",
        w.registered_models.get(full_name=model_name).owner,
        lifecycle_endpoint(catalog, schema),
    )
    print(json.dumps(publish_sample_evidence(spark, w, settings, workspace_dir, identity)))

# COMMAND ----------

# MAGIC %md
# MAGIC ## 2. Stop for independent review and approval
# MAGIC
# MAGIC Explicitly run **publish-evidence** with the trained numeric version first. This separate
# MAGIC demo publisher writes synthetic evaluation packs to the default setup placeholder only;
# MAGIC core refresh only reads packs. No permission is granted and no approval is created.
# MAGIC Run `mrm_refresh`. In the app, select `pd_lifecycle`, click **Request review** using trusted
# MAGIC app identity, inspect its published evidence and evaluation
# MAGIC metrics, then record a reviewer decision and an approver decision as separate authorized
# MAGIC people. Required security attestation and tier policy still apply. A conditional approval
# MAGIC requires the institution's conditions and mitigants. In Lakebase mode, run synchronization
# MAGIC before continuing so the UC approval gate sees the decisions. Re-running **train** creates
# MAGIC a new version that needs its own approval. Continue with its explicit `model_version`.

# COMMAND ----------

# MAGIC %md
# MAGIC ## 3. Serve the approved version
# MAGIC
# MAGIC The deployment gate checks the selected version immediately before endpoint mutation.
# MAGIC Missing, overdue or rejected approval stops execution. The endpoint serves that numeric
# MAGIC version; after deployment, the champion alias points at the same version.

# COMMAND ----------

from credit_pd.deploy import ensure_endpoint, smoke_score
from credit_pd.lifecycle import lifecycle_endpoint, require_approval

endpoint = lifecycle_endpoint(catalog, schema)
if step == "serve":
    require_approval(spark, catalog, settings.registry_schema, model_name, version)
    ensure_endpoint(
        w, endpoint, model_name, version, catalog, schema, inference_prefix="lifecycle_inference"
    )
    client.set_registered_model_alias(model_name, "champion", version)
    sample = spark.table(features_table).limit(5).toPandas()
    response = smoke_score(w, endpoint, sample[FEATURE_COLUMNS].to_dict(orient="records"))
    print(
        json.dumps(
            {
                "model_key": model_name,
                "model_version": version,
                "endpoint": endpoint,
                "predictions": response.predictions,
            }
        )
    )

# COMMAND ----------

# MAGIC %md
# MAGIC ## 4. Monitor performance and return to review
# MAGIC
# MAGIC Score a synthetic portfolio with labels into `lifecycle_scored`, create a label-aware
# MAGIC monitor, then refresh the registry. The app's Monitoring section shows harvested quality,
# MAGIC drift and performance evidence. Platform monitor runs can take time; absence of results
# MAGIC remains a visible evidence gap. Compare against the documented thresholds and open a new
# MAGIC review when results breach them. A monitoring run never grants approval automatically.

# COMMAND ----------

if step == "monitor":
    from datetime import UTC, datetime

    from credit_pd.monitor import create_inference_monitor, create_monitor_tolerantly
    from credit_pd.scoring import score_frame

    require_approval(spark, catalog, settings.registry_schema, model_name, version)
    approved_model = mlflow.pyfunc.load_model(f"models:/{model_name}/{version}")
    pdf = spark.table(features_table).toPandas()
    scored = score_frame(approved_model, pdf, version, datetime.now(UTC))
    spark.createDataFrame(scored).write.mode("overwrite").option(
        "overwriteSchema", "true"
    ).saveAsTable(scored_table)
    create_monitor_tolerantly(
        lambda: create_inference_monitor(
            table_name=scored_table,
            output_schema=f"{catalog}.{schema}",
            prediction_col="prediction",
            timestamp_col="scored_at",
            model_id_col="model_version",
            label_col="default_label",
            slicing_exprs=["credit_score <= 650", "credit_score > 650"],
            assets_dir=workspace_dir + "/monitoring/model_lifecycle",
        ),
        "lifecycle_scored",
    )
    print(
        json.dumps(
            {
                "model_key": model_name,
                "model_version": version,
                "monitor_table": scored_table,
                "next": "refresh and inspect monitoring",
            }
        )
    )

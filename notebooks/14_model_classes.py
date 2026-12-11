# Databricks notebook source
# MAGIC %md
# MAGIC # Govern a custom language model or a model service
# MAGIC
# MAGIC Choose one model class and run **register**, **evaluate**, **publish-evidence**, then trusted app Request review and
# MAGIC approval in the MRM app. Run **serve** for a custom LLM or **use** for an existing model
# MAGIC service only after approval. **monitor** repeats the same documented benchmark against
# MAGIC the live target. The MLflow ML example uses `13_model_lifecycle.py`.
# MAGIC Read `docs/model-classes.md` first. This optional example can incur model download,
# MAGIC fine-tuning, endpoint and inference costs. All example training/evaluation text is synthetic.

# COMMAND ----------

import json
from pathlib import Path

from databricks.sdk import WorkspaceClient

from osfi_mrm.config import Settings, declare_widgets
from osfi_mrm.model_classes import (
    ModelIdentity,
    register_service_model,
    require_approval,
    tag_registered_model,
)
from osfi_mrm.registry.ownership import require_managed_samples_schema

declare_widgets(dbutils)
for widget in (
    "workspace_dir",
    "model_class",
    "class_step",
    "model_version",
    "model_owner",
    "source_model",
    "source_revision",
    "fine_tune_steps",
    "custom_model_code",
    "model_service",
    "service_revision",
    "service_config_path",
):
    dbutils.widgets.text(widget, "")
w = WorkspaceClient()
settings = Settings.from_widgets(dbutils)
workspace_dir = dbutils.widgets.get("workspace_dir")
catalog, schema = require_managed_samples_schema(
    w, settings.catalog, settings.samples_schema, workspace_dir
)
kind = dbutils.widgets.get("model_class").strip()
step = dbutils.widgets.get("class_step").strip()
owner = dbutils.widgets.get("model_owner").strip()
if kind not in {"custom_llm", "model_service"}:
    raise ValueError("model_class must be custom_llm or model_service; use job 13 for mlflow_ml")
if step not in {"register", "evaluate", "publish-evidence", "serve", "use", "monitor"}:
    raise ValueError("class_step must be register, evaluate, publish-evidence, serve, use, or monitor")
if not owner:
    raise ValueError("model_owner must identify the accountable Databricks principal")
model_name = f"{catalog}.{schema}.{'custom_llm' if kind == 'custom_llm' else 'service_lifecycle'}"
version = dbutils.widgets.get("model_version").strip()
service = dbutils.widgets.get("model_service").strip()
service_revision = dbutils.widgets.get("service_revision").strip()
endpoint = f"mrm-custom-llm-{catalog}-{schema}".lower().replace("_", "-")[:63].rstrip("-")
target = endpoint if kind == "custom_llm" else service

# COMMAND ----------

# MAGIC %md
# MAGIC ## Register a candidate and retain its reproducibility inputs
# MAGIC
# MAGIC A custom LLM fine-tunes a CPU-compatible causal LM on three synthetic explanations,
# MAGIC saves weights and tokenizer, and logs them with MLflow. Select the source repository and
# MAGIC full commit explicitly. Five tiny training steps demonstrate ownership of the artifact;
# MAGIC they do not produce a production credit-advice model. The service path creates a registry
# MAGIC anchor for an already selected UC model service and a reviewed configuration revision.

# COMMAND ----------

import mlflow
import pandas as pd
from mlflow import MlflowClient

experiments = workspace_dir.removeprefix("/Workspace") + "/experiments"
w.workspace.mkdirs(experiments)
mlflow.set_experiment(f"{experiments}/{kind}_lifecycle")
mlflow.set_registry_uri("databricks-uc")
client = MlflowClient(registry_uri="databricks-uc")
service_config = None
if kind == "model_service":
    from custom_llm.targets import configuration_revision

    config_path = dbutils.widgets.get("service_config_path").strip()
    if not config_path.startswith("/Volumes/"):
        raise ValueError(
            "service_config_path must name a reviewed configuration JSON in a UC Volume"
        )
    service_config = json.loads(Path(config_path).read_text())
    digest = configuration_revision(service_config, service)
    if digest != service_revision:
        raise ValueError(
            "service_revision must match the SHA256 of the canonical configuration JSON"
        )
    version = service_revision

if step == "register" and kind == "custom_llm":
    import tempfile
    from importlib.metadata import version as package_version

    from custom_llm.train import TRAINING_TEXT, fine_tune

    source_model = dbutils.widgets.get("source_model").strip()
    source_revision = dbutils.widgets.get("source_revision").strip()
    with tempfile.TemporaryDirectory(prefix="mrm-custom-llm-") as output_dir:
        training_metrics = fine_tune(
            source_model,
            source_revision,
            output_dir,
            int(dbutils.widgets.get("fine_tune_steps") or "5"),
        )
        with mlflow.start_run(run_name="synthetic-custom-llm-training"):
            mlflow.log_params({"source_model": source_model, "source_revision": source_revision})
            mlflow.log_metrics(training_metrics)
            mlflow.log_dict({"text": TRAINING_TEXT}, "training/synthetic_text.json")
            example = pd.DataFrame({"prompt": ["What does PD mean in credit risk?"]})
            info = mlflow.pyfunc.log_model(
                name="custom_llm",
                python_model=dbutils.widgets.get("custom_model_code"),
                artifacts={"weights": output_dir},
                input_example=example,
                signature=mlflow.models.infer_signature(example, ["Probability of default."]),
                registered_model_name=model_name,
                pip_requirements=[
                    f"{p}=={package_version(p)}"
                    for p in ("mlflow", "torch", "transformers", "pandas", "accelerate")
                ],
            )
        version = str(info.registered_model_version)
    identity = ModelIdentity(model_name, version, kind, owner, target)
    tag_registered_model(client, identity)
    client.set_registered_model_alias(model_name, "candidate", version)
    w.registered_models.update(full_name=model_name, owner=owner)
    print(
        json.dumps(
            {
                "model_key": model_name,
                "model_version": version,
                "next": "evaluate, publish-evidence, refresh, then Request review in the trusted app",
            }
        )
    )
elif step == "register":
    register_service_model(
        model_name,
        service,
        service_revision,
        owner,
        "Synthetic credit-explanation benchmark of the selected model service. "
        "Revision identifies its reviewed configuration snapshot; no local weights.",
        client=client,
        w=w,
    )
    print(
        json.dumps(
            {
                "model_key": model_name,
                "model_version": version,
                "next": "evaluate, publish-evidence, refresh, then Request review in the trusted app",
            }
        )
    )

# COMMAND ----------

# MAGIC %md
# MAGIC ## Evaluate, document and submit the candidate for independent approval
# MAGIC
# MAGIC Both classes run the same versioned synthetic benchmark and log predictions, metrics,
# MAGIC dataset digest, threshold policy and outcome to MLflow and the MRM evaluation registry.
# MAGIC A pass does not grant approval. Explicitly run **publish-evidence** next: the separate demo
# MAGIC builder publishes synthetic evaluation JSON, SHA256 and artifact URI only to the default
# MAGIC setup placeholder for managed sample models. Core refresh only reads this source.
# MAGIC Refresh, click **Request review** in the trusted app, then obtain independent review and
# MAGIC approval. Rebuilding changed evidence requires renewed approval. The first service evaluation uses restricted validation
# MAGIC access; production use requires the approved configuration. Failed calls record an error.

# COMMAND ----------

from custom_llm.evaluation import EVALUATION_ROWS, dataset_digest, evaluate

from osfi_mrm.evaluations import record_evaluation

if step != "register":
    identity = ModelIdentity(model_name, version, kind, owner, target)
    if step == "publish-evidence":
        from credit_pd.evidence_publisher import publish_sample_evidence

        print(json.dumps(publish_sample_evidence(spark, w, settings, workspace_dir, identity)))
    if step in {"serve", "use", "monitor"}:
        require_approval(spark, catalog, settings.registry_schema, identity)
    if step in {"evaluate", "monitor", "use"}:
        if kind == "custom_llm" and step == "evaluate":
            candidate = mlflow.pyfunc.load_model(f"models:/{model_name}/{version}")

            def predict(prompt):
                return candidate.predict(pd.DataFrame({"prompt": [prompt]}))[0]
        elif kind == "custom_llm":
            from custom_llm.targets import require_served_version

            require_served_version(w, endpoint, model_name, version)

            def predict(prompt):
                response = w.serving_endpoints.query(
                    name=endpoint, dataframe_records=[{"prompt": prompt}]
                )
                return response.predictions[0]
        else:
            from openai import OpenAI

            gateway = OpenAI(
                api_key=w.config.authenticate()["Authorization"].split(" ", 1)[1],
                base_url=w.config.host.rstrip("/") + "/ai-gateway/mlflow/v1",
            )

            def predict(prompt):
                return gateway.responses.create(
                    model=service,
                    input=[{"role": "user", "content": prompt}],
                    max_output_tokens=128,
                ).output_text

        with mlflow.start_run(run_name=f"{kind}-{step}") as run:
            mlflow.log_dict({"rows": EVALUATION_ROWS}, "evaluation/dataset.json")
            if service_config is not None:
                mlflow.log_dict(service_config, "evaluation/service_config.json")
            metrics, outcome, notes = {}, "error", ""
            try:
                metrics, predictions, outcome = evaluate(predict)
                mlflow.log_metrics(metrics)
                mlflow.log_dict({"rows": predictions}, "evaluation/predictions.json")
            except Exception as error:  # noqa: BLE001 - persist failed evaluation evidence
                # Persist the error class without provider responses, credentials or prompts.
                notes = f"Evaluation failed: {type(error).__name__}"
            mlflow.set_tags({"mrm_model_class": kind, "mrm_evaluation_outcome": outcome})
            record_evaluation(
                spark,
                catalog,
                settings.registry_schema,
                identity=identity,
                run_id=run.info.run_id,
                dataset_uri=f"runs:/{run.info.run_id}/evaluation/dataset.json",
                dataset_digest=dataset_digest(),
                metrics=metrics,
                artifacts=[f"runs:/{run.info.run_id}/evaluation"],
                outcome=outcome,
                evaluator="custom_llm.keyword_benchmark.v1",
                thresholds={"keyword_accuracy_min": 2 / 3, "nonempty_rate_min": 1},
                notes=notes
                or f"{step}: synthetic keyword benchmark; requires human semantic/safety review",
            )
            print(
                json.dumps(
                    {
                        "model_key": model_name,
                        "model_version": version,
                        "evaluation_run_id": run.info.run_id,
                        "outcome": outcome,
                    }
                )
            )
            if outcome == "error":
                raise RuntimeError("Evaluation failed; inspect the recorded run and fix the target")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Deploy only the approved custom artifact
# MAGIC
# MAGIC The custom serving endpoint loads the logged local weights, with no provider API calls.
# MAGIC A model service already supplies inference; its **use** step validates approval and
# MAGIC performs the benchmark through Unity Gateway. Service creation and permission changes
# MAGIC remain explicit administrator actions through the Databricks CLI.

# COMMAND ----------

if step == "serve":
    if kind != "custom_llm":
        raise ValueError(
            "Use class_step=use for model_service; it has no custom endpoint to deploy"
        )
    from credit_pd.deploy import ensure_endpoint

    require_approval(spark, catalog, settings.registry_schema, identity)
    ensure_endpoint(
        w, endpoint, model_name, version, catalog, schema, inference_prefix="custom_llm_inference"
    )
    client.set_registered_model_alias(model_name, "champion", version)
    print(
        json.dumps(
            {
                "endpoint": endpoint,
                "model_version": version,
                "next": "monitor, refresh registry evidence, synchronize Lakebase",
            }
        )
    )

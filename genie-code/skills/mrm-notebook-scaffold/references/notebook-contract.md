# Notebook contract

What the scaffolded notebook must contain so that the MRM registry, the rule packs and the
pre-validation agent can read it. The refresh job **harvests**; nothing here writes to the
registry.

## What is read, and from where

| Reader | Reads | Set in the notebook by |
|---|---|---|
| Inventory and rules | Registered model, version, `champion` alias, owner, model type, risk tier | `mlflow.register_model`, `MlflowClient().set_registered_model_alias(name, "champion", version)`, governed tags |
| Rule `data_lineage` | Training tables logged as MLflow dataset inputs | `mlflow.log_input(mlflow.data.load_delta(table_name=...), context="training")` |
| Rule `monitoring` | Data-quality monitors on the inference table or on tables named in `mrm_monitored_tables` | Monitor setup, plus the tag |
| Rule `eval_evidence` (agents) | MLflow GenAI evaluation runs (`*/mean` metrics) | `mlflow.genai.evaluate(...)` |
| Evidence pack and pre-validation | Registered-model description, version description, run description, parameters, metrics, signature, flavors, the notebook's markdown and its text outputs | `client.update_registered_model(name, description=...)`, `client.update_model_version(name, version, description=...)`, `mlflow.set_tag("mlflow.note.content", ...)`, `mlflow.log_params`, `mlflow.log_metrics`, `infer_signature` |

Write the descriptions as Markdown. The run description (`mlflow.note.content`) should summarize
the methodology and the result, the version description what changed in this version, and the
registered-model description the purpose and intended use.

## Governed tags

Set these on the registered model or the model version. The `model_*` names in the second column
are read as fallbacks.

| Tag | Values | Fallback |
|---|---|---|
| `mrm_use_case` | Free text, for example `retail_credit_pd` | `use_case` |
| `mrm_model_type` | `classifier`, `regressor`, `glm`, `simulation`, `agent` | `model_type` |
| `mrm_risk_tier` | The institution's tiers, for example `tier_1` | `risk_tier` |
| `mrm_materiality` | `HIGH`, `MEDIUM`, `LOW` | `model_materiality` |
| `mrm_complexity` | `HIGH`, `MEDIUM`, `LOW` | `model_complexity` |
| `mrm_review_status` | `REQUESTED`, `IN_REVIEW`, `REVIEWED` | `model_review` |
| `mrm_monitored_tables` | Comma-separated fully qualified table names | `monitored_tables` |
| `mrm_owner` | Team or person (experiment-only models; registered models use the Unity Catalog owner) | `owner` |

## Notebook format

- First line: `# Databricks notebook source`.
- Separate cells with `# COMMAND ----------`.
- Markdown cells start with `# MAGIC %md`, and every following line starts with `# MAGIC `.
- Widgets must be declared with empty defaults, for example `dbutils.widgets.text("catalog", "")`.
- Put the training code in clearly marked cells with `# TODO(developer)` where data or modelling
  choices go. Cells must be runnable once those are filled in.

## Registration cell (shape)

```python
import mlflow
from mlflow import MlflowClient
from mlflow.models import infer_signature

mlflow.set_registry_uri("databricks-uc")
client = MlflowClient()
model_name = f"{catalog}.{schema}.{model_short_name}"  # TODO(developer)

with mlflow.start_run() as run:
    mlflow.log_input(mlflow.data.load_delta(table_name=train_table), context="training")
    mlflow.log_params(params)
    mlflow.log_metrics(holdout_metrics)
    mlflow.set_tag("mlflow.note.content", RUN_DESCRIPTION)  # methodology + result (Markdown)
    info = mlflow.sklearn.log_model(model, name="model",
                                    signature=infer_signature(X_holdout, model.predict(X_holdout)))

mv = mlflow.register_model(info.model_uri, model_name)
client.update_registered_model(model_name, description=MODEL_DESCRIPTION)
client.update_model_version(model_name, mv.version, description=VERSION_DESCRIPTION)
client.set_registered_model_alias(model_name, "champion", mv.version)
for key, value in {
    "mrm_use_case": "...", "mrm_model_type": "classifier", "mrm_risk_tier": "...",
    "mrm_materiality": "HIGH", "mrm_complexity": "MEDIUM", "mrm_review_status": "REQUESTED",
}.items():
    client.set_registered_model_tag(model_name, key, value)
```

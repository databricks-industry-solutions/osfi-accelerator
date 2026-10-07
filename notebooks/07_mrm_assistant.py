# Databricks notebook source
# MAGIC %md
# MAGIC # 07 · MRM assistant (optional)
# MAGIC
# MAGIC A tool-calling agent that answers governance questions using only the registry's UC functions
# MAGIC (`get_model_gaps`, `list_models_by_gap`). It is registered to Unity Catalog, evaluated with MLflow
# MAGIC GenAI scorers including a custom groundedness scorer, and deployed with `agents.deploy`.

# COMMAND ----------

import os
from pathlib import Path

import mlflow
from databricks import agents
from databricks.sdk import WorkspaceClient
from mlflow import MlflowClient
from mlflow.models.resources import DatabricksFunction, DatabricksServingEndpoint

import osfi_mrm.assistant as assistant_pkg
from osfi_mrm.assistant.evaluation import run_evaluation
from osfi_mrm.config import Settings, declare_widgets

declare_widgets(dbutils)
dbutils.widgets.text("workspace_dir", "")
settings = Settings.from_widgets(dbutils)
workspace_dir = dbutils.widgets.get("workspace_dir")
assert workspace_dir, "workspace_dir is a required job parameter"
env = {
    "MRM_CATALOG": settings.catalog,
    "MRM_SCHEMA": settings.registry_schema,
    "MRM_LLM_ENDPOINT": settings.llm_endpoint,
}
os.environ.update(env)

# MLflow experiments live under the deployed bundle folder; make sure it exists.
experiments = workspace_dir.removeprefix("/Workspace") + "/experiments"
WorkspaceClient().workspace.mkdirs(experiments)

mlflow.set_registry_uri("databricks-uc")
mlflow.set_experiment(experiments + "/mrm_assistant")
uc_model_name = f"{settings.registry}.mrm_assistant"
resources = [
    DatabricksServingEndpoint(endpoint_name=settings.llm_endpoint),
    DatabricksFunction(function_name=f"{settings.registry}.get_model_gaps"),
    DatabricksFunction(function_name=f"{settings.registry}.list_models_by_gap"),
]
input_example = {"input": [{"role": "user", "content": "Which models are missing monitoring?"}]}

# Resolve agent.py via the installed package (git-independent).
agent_path = str(Path(assistant_pkg.__file__).parent / "agent.py")

# COMMAND ----------

with mlflow.start_run() as run:
    mlflow.set_tags({"mrm_model_type": "agent", "mrm_use_case": "mrm_assistant"})

    info = mlflow.pyfunc.log_model(
        name="mrm_assistant",
        python_model=agent_path,
        input_example=input_example,
        resources=resources,
        # Pinned to match the serverless job env: the serving container rebuilds
        # from these, and loose langchain-ecosystem pins risk ResolutionTooDeep.
        pip_requirements=[
            "mlflow==3.16.0",
            "databricks-langchain",
            "langgraph==1.1.6",
            "databricks-agents==1.11.0",
            "databricks-sdk==0.138.0",
            "pydantic==2.13.5",
        ],
    )
    print(f"Logged model URI: {info.model_uri}")

reg = mlflow.register_model(info.model_uri, name=uc_model_name)
print(f"Registered {uc_model_name} version {reg.version}")

client = MlflowClient()
client.set_registered_model_alias(uc_model_name, "champion", reg.version)
print(f"Set @champion alias -> version {reg.version}")

client.set_model_version_tag(uc_model_name, reg.version, "mrm_model_type", "agent")
print("model_type version tag set.")

# COMMAND ----------

# mlflow.pyfunc.load_model returns a wrapper whose .predict() returns
# {"output": [{"content": [{"text": "...", ...}], ...}]}
loaded = mlflow.pyfunc.load_model(info.model_uri)


def predict_fn(query):
    response = loaded.predict({"input": [{"role": "user", "content": query}]})
    return response["output"][0]["content"][0]["text"]


# COMMAND ----------

row = spark.sql(
    f"SELECT model_key FROM {settings.table('model_inventory')}"
    " WHERE registration_status = 'unregistered' ORDER BY model_key LIMIT 1").first()
results = run_evaluation(predict_fn, row["model_key"] if row else None)
print(f"Evaluation run ID: {results.run_id}")
display(results.metrics)

# COMMAND ----------

# agents.deploy is async (~15 min). Creates an agent serving endpoint, review app and feedback model.
version = client.get_model_version_by_alias(uc_model_name, "champion").version
deployment = agents.deploy(
    uc_model_name,
    version,
    scale_to_zero=True,
    tags={"mrm_model_type": "agent"},
    environment_vars=env,
)
print(f"Endpoint name:  {deployment.endpoint_name}")
print(f"Review app URL: {deployment.review_app_url}")
display({"endpoint_name": deployment.endpoint_name, "review_app_url": deployment.review_app_url})

# Databricks notebook source
# MAGIC %md
# MAGIC # 04 · Sample: Underwriting policy agent (GenAI)
# MAGIC
# MAGIC An underwriting team ships a tool-calling agent over UC functions, evaluates it with MLflow
# MAGIC GenAI scorers, and deploys it with an inference table.

# COMMAND ----------

dbutils.widgets.text("catalog", "")
dbutils.widgets.text("samples_schema", "")
dbutils.widgets.text("workspace_dir", "")
dbutils.widgets.text("llm_endpoint", "")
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

llm_endpoint = dbutils.widgets.get("llm_endpoint")
assert llm_endpoint, "llm_endpoint is a required job parameter"

# COMMAND ----------

from underwriting_agent.knowledge import policy_rows

spark.createDataFrame(policy_rows()).write.mode("overwrite").saveAsTable(
    f"{catalog}.{schema}.underwriting_policies"
)
display(spark.table(f"{catalog}.{schema}.underwriting_policies"))

# COMMAND ----------

from underwriting_agent.knowledge import PRODUCT_THRESHOLDS

# lookup_underwriting_policy: scalar subquery over underwriting_policies.
create_lookup_sql = f"""
CREATE OR REPLACE FUNCTION {catalog}.{schema}.lookup_underwriting_policy(topic STRING)
RETURNS STRING
COMMENT 'Returns policy text for topic. Keys: min_fico, max_dti, max_ltv, doc_requirements.'
RETURN (
    SELECT MAX(p.section_text)
    FROM {catalog}.{schema}.underwriting_policies AS p
    WHERE p.topic = lookup_underwriting_policy.topic
)
"""
spark.sql(create_lookup_sql)
display(
    spark.sql(
        f"SELECT {catalog}.{schema}.lookup_underwriting_policy('min_fico') AS section_text"
    )
)

# evaluate_applicant: CASE-based eligibility; thresholds rendered from PRODUCT_THRESHOLDS.
when_clauses = []
for product, t in PRODUCT_THRESHOLDS.items():
    min_fico = t["min_fico"]
    max_dti = t["max_dti"]
    max_ltv = t["max_ltv"]
    fico_check = f"evaluate_applicant.fico >= {min_fico}"
    dti_check = f"evaluate_applicant.dti <= {max_dti}"
    ltv_check = f"evaluate_applicant.ltv <= {max_ltv}"
    eligible_check = f"{fico_check} AND {dti_check} AND {ltv_check}"
    fico_case = f"CASE WHEN {fico_check} THEN 'PASS' ELSE 'FAIL' END"
    dti_case = f"CASE WHEN {dti_check} THEN 'PASS' ELSE 'FAIL' END"
    ltv_case = f"CASE WHEN {ltv_check} THEN 'PASS' ELSE 'FAIL' END"
    eligible_case = f"CASE WHEN {eligible_check} THEN 'true' ELSE 'false' END"
    clause_lines = [
        f"  WHEN evaluate_applicant.product = '{product}' THEN",
        "    CONCAT(",
        f"      'product={product} | ',",
        f"      'fico ', {fico_case}, ' (min {min_fico}) | ',",
        f"      'dti ', {dti_case}, ' (max {max_dti}) | ',",
        f"      'ltv ', {ltv_case}, ' (max {max_ltv}) | ',",
        f"      'eligible=', {eligible_case}",
        "    )",
    ]
    when_clauses.append("\n".join(clause_lines))

when_block = "\n".join(when_clauses)
create_evaluate_sql = f"""
CREATE OR REPLACE FUNCTION {catalog}.{schema}.evaluate_applicant(
    product STRING,
    fico    INT,
    dti     DOUBLE,
    ltv     DOUBLE
)
RETURNS STRING
COMMENT 'Eligibility check: per-criterion PASS/FAIL for product, fico, dti, ltv (decimals).'
RETURN CASE
{when_block}
  ELSE CONCAT('unknown product: ', evaluate_applicant.product)
END
"""
spark.sql(create_evaluate_sql)
display(
    spark.sql(
        f"SELECT {catalog}.{schema}.evaluate_applicant('conventional', 720, 0.35, 0.80) AS result"
    )
)

# COMMAND ----------

import os
from pathlib import Path

import mlflow
import underwriting_agent
from mlflow import MlflowClient
from mlflow.models.resources import DatabricksFunction, DatabricksServingEndpoint
from underwriting_agent.evaluation import run_evaluation

# agent.py (Models-from-Code) reads these at log time and again inside the serving container.
os.environ["UW_CATALOG"] = catalog
os.environ["UW_SCHEMA"] = schema
os.environ["UW_LLM_ENDPOINT"] = llm_endpoint

mlflow.set_registry_uri("databricks-uc")
mlflow.set_experiment(f"{experiments}/uw_agent")

uc_model_name = f"{catalog}.{schema}.uw_agent"

resources = [
    DatabricksServingEndpoint(endpoint_name=os.environ["UW_LLM_ENDPOINT"]),
    DatabricksFunction(function_name=f"{catalog}.{schema}.lookup_underwriting_policy"),
    DatabricksFunction(function_name=f"{catalog}.{schema}.evaluate_applicant"),
]

input_example = {
    "input": [
        {
            "role": "user",
            "content": "What is the minimum FICO score for a conventional loan?",
        }
    ]
}

# Resolve agent.py via the installed package (the subpackage is pip-installed into the
# job env, so agent.py sits alongside its __init__.py).
agent_path = str(Path(underwriting_agent.__file__).parent / "agent.py")

with mlflow.start_run() as run:
    mlflow.set_tag("mrm_model_type", "agent")

    info = mlflow.pyfunc.log_model(
        name="uw_agent",
        python_model=agent_path,
        input_example=input_example,
        resources=resources,
        # Pinned to match the serverless job env: the serving container rebuilds from
        # these, and loose langchain-ecosystem pins risk ResolutionTooDeep.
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
client.set_registered_model_tag(uc_model_name, "mrm_use_case", "underwriting")
client.set_model_version_tag(uc_model_name, reg.version, "mrm_model_type", "agent")

# COMMAND ----------

# Load the logged model to build the eval predict_fn.
# mlflow.pyfunc.load_model returns a _ResponsesAgentPyfuncWrapper whose .predict()
# returns a dict: {"output": [{"content": [{"text": "...", ...}], ...}]}
loaded = mlflow.pyfunc.load_model(info.model_uri)


def predict_fn(query):
    response = loaded.predict({"input": [{"role": "user", "content": query}]})
    return response["output"][0]["content"][0]["text"]


results = run_evaluation(predict_fn)
print(f"Evaluation run ID: {results.run_id}")
display(results.metrics)

# COMMAND ----------

from databricks import agents
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.serving import AiGatewayInferenceTableConfig

version = MlflowClient().get_model_version_by_alias(uc_model_name, "champion").version
print(f"Resolved @champion -> version {version}")

# agents.deploy is async (~15 min).
# Creates: agent serving endpoint + review app + feedback model.
deployment = agents.deploy(
    uc_model_name,
    version,
    scale_to_zero=True,
    tags={"mrm_model_type": "agent"},
    environment_vars={
        "UW_CATALOG": catalog,
        "UW_SCHEMA": schema,
        "UW_LLM_ENDPOINT": os.environ["UW_LLM_ENDPOINT"],
    },
)
print(f"Endpoint name:  {deployment.endpoint_name}")
print(f"Review app URL: {deployment.review_app_url}")

# AI Gateway inference tables are the supported capture path for agent traces.
w = WorkspaceClient()
w.serving_endpoints.put_ai_gateway(
    name=deployment.endpoint_name,
    inference_table_config=AiGatewayInferenceTableConfig(
        catalog_name=catalog,
        schema_name=schema,
        table_name_prefix="uw_agent_inference",
        enabled=True,
    ),
)
print("AI Gateway inference table configured.")

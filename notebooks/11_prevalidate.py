# Databricks notebook source
# MAGIC %md
# MAGIC # 11 · Agentic pre-validation
# MAGIC
# MAGIC Assesses each model's **documentation and evidence** against a supervisory guideline. A
# MAGIC planner maps the guideline's real sections onto MRM domains, one specialist per domain
# MAGIC judges the submission requirement by requirement (ready, strengthen, missing,
# MAGIC over_indexed, deferred, not_applicable), and every verdict is checked against the
# MAGIC section it cites. Results go to `prevalidation_runs` and `prevalidation_findings`.
# MAGIC
# MAGIC This is a developer-stage advisory, not a validation. Deterministic findings still come
# MAGIC only from the rule packs. Needs the guideline corpus (`10_load_guidelines`).

# COMMAND ----------

from databricks.sdk import WorkspaceClient
from mrm_agent.retry import with_retries

from osfi_mrm.config import Settings, declare_widgets, identifier, require_llm_endpoint
from osfi_mrm.prevalidation.run import run_for_models
from osfi_mrm.rules.candidates import query_endpoint

declare_widgets(dbutils)
dbutils.widgets.text("guideline_name", "")
dbutils.widgets.text("model_keys", "")  # comma-separated; blank = every registered model
dbutils.widgets.text("guideline_function_schema", "")  # blank = the registry schema
settings = Settings.from_widgets(dbutils)
require_llm_endpoint(settings.llm_endpoint)  # AI is off unless llm_endpoint is set
guideline = dbutils.widgets.get("guideline_name").strip()
if not guideline:
    raise ValueError("guideline_name is required (see list_guidelines())")
fn_schema = dbutils.widgets.get("guideline_function_schema").strip() or settings.registry
fn_schema = ".".join(identifier(p, "guideline_function_schema") for p in fn_schema.split("."))
keys = [k.strip() for k in dbutils.widgets.get("model_keys").split(",") if k.strip()]

w = WorkspaceClient()


complete = with_retries(
    lambda messages: query_endpoint(w, settings.llm_endpoint, messages, max_tokens=8000))


runs = run_for_models(spark, settings, guideline=guideline, fn_schema=fn_schema, model_keys=keys,
                      complete=complete)

# COMMAND ----------

display(spark.sql(
    f"SELECT model_key, domain, anchor, verdict, cited, requirement, next_step "
    f"FROM {settings.table('prevalidation_latest')} WHERE guideline = :g "
    "ORDER BY model_key, domain, section_id", args={"g": guideline}))

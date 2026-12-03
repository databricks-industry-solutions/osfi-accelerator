# Databricks notebook source
# MAGIC %md
# MAGIC # 07 · Measure the model risk appetite
# MAGIC
# MAGIC Measures every limit of the published model risk appetite (OSFI E-23 1.2, 2.2) against the
# MAGIC `model_facts` view, writes `appetite_status` and `appetite_scope`, appends `appetite_history`,
# MAGIC and keeps one Databricks SQL alert that emails `appetite_emails` when any limit is breached.
# MAGIC The shipped statement is a **synthetic sample**
# MAGIC (`src/osfi_mrm/appetite/statements/sample_model_risk_appetite.yaml`); replace it with yours.

# COMMAND ----------

from databricks.sdk import WorkspaceClient

from osfi_mrm.appetite.run import run_appetite
from osfi_mrm.config import Settings, declare_widgets

declare_widgets(dbutils)
dbutils.widgets.text("warehouse_id", "")
dbutils.widgets.text("appetite_emails", "")
settings = Settings.from_widgets(dbutils)
result = run_appetite(spark, WorkspaceClient(), settings,
                      warehouse_id=dbutils.widgets.get("warehouse_id").strip() or None,
                      emails=dbutils.widgets.get("appetite_emails"))
print(result)

# COMMAND ----------

display(spark.sql(f"SELECT statement_ref, title, actual, operator, threshold, status, mode, "
                  f"breached_since FROM {settings.table('appetite_status')} ORDER BY statement_ref"))

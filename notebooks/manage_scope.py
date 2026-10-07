# Databricks notebook source
# MAGIC %md
# MAGIC # Manage discovery scope
# MAGIC
# MAGIC Bring more of your estate under MRM without redeploying: add a catalog or
# MAGIC `catalog.schema`, remove one, or remove a single model. Run the **MRM refresh** job
# MAGIC afterwards (or let its schedule pick the change up).

# COMMAND ----------

from osfi_mrm import scope_ops
from osfi_mrm.config import Settings, declare_widgets

declare_widgets(dbutils)
dbutils.widgets.dropdown("action", "list", ["list", "add", "remove", "remove-model"])
dbutils.widgets.text("value", "")  # scope for add/remove, model_key for remove-model
settings = Settings.from_widgets(dbutils)
action, value = dbutils.widgets.get("action"), dbutils.widgets.get("value").strip()
user = spark.sql("SELECT current_user() AS u").first()["u"]

if action == "add":
    scope_ops.add_scope(spark, settings, value, added_by=user)
elif action == "remove":
    print("purged:", scope_ops.remove_scope(spark, settings, value))
elif action == "remove-model":
    scope_ops.remove_model(spark, settings, value)

# COMMAND ----------

print("bundle scopes:", [str(s) for s in settings.discovery_scopes])
display(spark.table(settings.table("harvest_scopes")))

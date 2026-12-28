# Databricks notebook source
# MAGIC %md
# MAGIC # 00 · Setup the MRM registry
# MAGIC
# MAGIC Creates (idempotently) the registry and samples schemas, the registry and framework tables,
# MAGIC the registry views (including `mrm_scorecard` and `signoff_status`), the UC functions (sign-off, appetite and gap reads for Genie and MCP), and the UC comments
# MAGIC that ground Genie. When run by the install job it also grants the app's service
# MAGIC principal read access to the registry and `SELECT, MODIFY` on `signoff_decisions`,
# MAGIC `signoff_conditions`, `signoff_conditions_met`, `signoff_submissions` and `control_attestations` (it is their only writer: sign-off data
# MAGIC contract 0.3, rule 6), and
# MAGIC creates the "MRM Registry" Genie space (the Genie API needs the tables to exist first, so it
# MAGIC is not a bundle resource).
# MAGIC
# MAGIC `evidence_packs` (job parameter, `catalog.schema.name`) is the evidence pack source the
# MAGIC registry reads and never writes. With the default `<registry>.evidence_packs`, an empty
# MAGIC placeholder is created only if nothing of that name exists; a source elsewhere must exist.
# MAGIC
# MAGIC It also creates the `frameworks` volume and seeds `maps/` with the framework maps
# MAGIC committed in the repo's `frameworks/` folder (see docs/frameworks.md).

# COMMAND ----------

from pathlib import Path

from databricks.sdk import WorkspaceClient

from osfi_mrm.config import Settings, declare_widgets
from osfi_mrm.frameworks.store import MAPS, seed_maps, volume_path
from osfi_mrm.registry.setup import run_setup

declare_widgets(dbutils)
dbutils.widgets.text("app_principal", "")
dbutils.widgets.text("warehouse_id", "")
dbutils.widgets.text("frameworks_seed_dir", "")
settings = Settings.from_widgets(dbutils)
space_id = run_setup(
    spark,
    WorkspaceClient(),
    settings,
    dbutils.widgets.get("app_principal").strip() or None,
    dbutils.widgets.get("warehouse_id").strip() or None,
)
print(f"Genie space id: {space_id}")
seed_dir = dbutils.widgets.get("frameworks_seed_dir").strip()
if seed_dir:
    print(f"Seeded {volume_path(settings) / MAPS}: {seed_maps(Path(seed_dir), volume_path(settings) / MAPS)}")

# COMMAND ----------

display(spark.sql(f"SHOW TABLES IN {settings.registry}"))

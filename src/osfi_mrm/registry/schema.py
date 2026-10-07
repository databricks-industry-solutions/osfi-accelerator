"""Registry schema DDL for the MRM harvester.

Provides ``registry_ddl`` (pure, testable); ``osfi_mrm.registry.setup`` runs it.
"""

from __future__ import annotations


def registry_ddl(catalog: str, schema: str) -> list[str]:
    """Return the five CREATE TABLE statements for the MRM registry.

    Parameters
    ----------
    catalog:
        Unity Catalog catalog name.
    schema:
        Schema (database) name inside the catalog.

    Returns
    -------
    list[str]
        Five ``CREATE TABLE IF NOT EXISTS … USING DELTA`` strings in this order:
        ``model_inventory``, ``lineage_edges``, ``monitoring_snapshots``,
        ``gap_findings``, ``harvest_scopes``.
    """
    return [
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.model_inventory (
    model_key STRING,
    catalog STRING,
    schema STRING,
    use_case STRING,
    registered_model_name STRING,
    model_version STRING,
    champion_version STRING,
    model_type STRING,
    owner STRING,
    experiment_id STRING,
    run_id STRING,
    endpoint_name STRING,
    inference_table STRING,
    monitor_tables ARRAY<STRING>,
    uc_functions ARRAY<STRING>,
    registration_status STRING,
    harvested_at TIMESTAMP,
    details VARIANT
) USING DELTA""",
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.lineage_edges (
    model_key STRING,
    edge_type STRING,
    target STRING,
    provenance STRING,
    context STRING,
    harvested_at TIMESTAMP
) USING DELTA""",
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.monitoring_snapshots (
    model_key STRING,
    source STRING,
    metric_name STRING,
    metric_value DOUBLE,
    window_start TIMESTAMP,
    window_end TIMESTAMP,
    harvested_at TIMESTAMP
) USING DELTA""",
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.gap_findings (
    model_key STRING,
    dimension STRING,
    severity STRING,
    message STRING,
    detail STRING,
    analyzed_at TIMESTAMP
) USING DELTA""",
        (
            f"CREATE TABLE IF NOT EXISTS {catalog}.{schema}.harvest_scopes"
            " (scope STRING, active BOOLEAN, added_at TIMESTAMP, added_by STRING) USING DELTA"
        ),
    ]

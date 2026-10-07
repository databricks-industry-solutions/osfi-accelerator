"""Pure registry helpers: purge statements, scorecard DDL."""

from __future__ import annotations


def model_purge_statements(catalog: str, registry_schema: str) -> list[str]:
    """DELETE statements purging one model from every registry table.

    Bind the key at execution: ``spark.sql(stmt, args={"model_key": key})``.
    """
    tables = ["model_inventory", "lineage_edges", "monitoring_snapshots", "gap_findings"]
    return [
        f"DELETE FROM {catalog}.{registry_schema}.{t} WHERE model_key = :model_key"
        for t in tables
    ]


def scorecard_view_ddl(catalog: str, registry_schema: str) -> str:
    """Return CREATE OR REPLACE VIEW DDL for the MRM scorecard.

    The view joins ``model_inventory`` with an aggregation over ``gap_findings``
    that computes gap counts, severity ranks, and dimension lists.

    Parameters
    ----------
    catalog:
        Unity Catalog catalog name.
    registry_schema:
        Schema (database) name inside the catalog.

    Returns
    -------
    str
        A ``CREATE OR REPLACE VIEW … AS SELECT …`` DDL string.
    """
    return (
        f"CREATE OR REPLACE VIEW {catalog}.{registry_schema}.mrm_scorecard AS\n"
        "SELECT\n"
        "    i.model_key,\n"
        "    i.schema,\n"
        "    i.use_case,\n"
        "    i.model_type,\n"
        "    i.registration_status,\n"
        "    i.endpoint_name,\n"
        "    coalesce(g.gap_count, 0) AS gap_count,\n"
        "    CASE g.sev_rank WHEN 3 THEN 'high' WHEN 2 THEN 'warn' WHEN 1 THEN 'info' END"
        " AS max_severity,\n"
        "    g.dimensions\n"
        f"FROM {catalog}.{registry_schema}.model_inventory i\n"
        "LEFT JOIN (\n"
        "    SELECT\n"
        "        model_key,\n"
        "        count(*) AS gap_count,\n"
        "        max(CASE severity WHEN 'high' THEN 3 WHEN 'warn' THEN 2"
        " WHEN 'info' THEN 1 ELSE 0 END) AS sev_rank,\n"
        "        array_join(collect_set(dimension), ',') AS dimensions\n"
        f"    FROM {catalog}.{registry_schema}.gap_findings\n"
        "    GROUP BY model_key\n"
        ") g ON i.model_key = g.model_key"
    )

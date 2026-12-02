"""Pure registry helpers: purge statements, scorecard and sign-off status DDL."""

from __future__ import annotations


def model_purge_statements(catalog: str, registry_schema: str) -> list[str]:
    """DELETE statements purging one model from every registry table.

    Bind the key at execution: ``spark.sql(stmt, args={"model_key": key})``.
    """
    # signoff_decisions and prevalidation_* are deliberately not purged: they are audit records.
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


def signoff_status_view_ddl(catalog: str, registry_schema: str) -> str:
    """CREATE OR REPLACE VIEW DDL for ``signoff_status``: one row per inventory model.

    ``signoff_state`` comes from the latest *approver* decision for the harvested version:
    ``approved`` / ``conditional`` / ``rejected``, ``review_due`` when that decision's
    ``next_review_date`` has passed, and ``pending`` when there is no approver decision.
    """
    r = f"{catalog}.{registry_schema}"
    return (
        f"CREATE OR REPLACE VIEW {r}.signoff_status AS\n"
        "WITH ranked AS (\n"
        "    SELECT *, row_number() OVER (\n"
        "        PARTITION BY model_key, model_version, role ORDER BY decided_at DESC) AS rn\n"
        f"    FROM {r}.signoff_decisions\n"
        ")\n"
        "SELECT\n"
        "    i.model_key,\n"
        "    i.model_version,\n"
        "    CASE\n"
        "        WHEN a.decision IS NULL THEN 'pending'\n"
        "        WHEN a.decision = 'reject' THEN 'rejected'\n"
        "        WHEN a.next_review_date < current_date() THEN 'review_due'\n"
        "        WHEN a.decision = 'condition' THEN 'conditional'\n"
        "        ELSE 'approved'\n"
        "    END AS signoff_state,\n"
        "    a.decision,\n"
        "    a.decided_by,\n"
        "    a.decided_at,\n"
        "    a.next_review_date,\n"
        "    a.conditions,\n"
        "    v.decision AS reviewer_decision,\n"
        "    v.decided_at AS reviewer_decided_at\n"
        f"FROM {r}.model_inventory i\n"
        "LEFT JOIN ranked a ON a.model_key = i.model_key AND a.model_version = i.model_version\n"
        "    AND a.role = 'approver' AND a.rn = 1\n"
        "LEFT JOIN ranked v ON v.model_key = i.model_key AND v.model_version = i.model_version\n"
        "    AND v.role = 'reviewer' AND v.rn = 1"
    )


def prevalidation_latest_view_ddl(catalog: str, registry_schema: str) -> str:
    """CREATE OR REPLACE VIEW DDL for ``prevalidation_latest``: the findings of the most recent
    successful pre-validation run per model, version and guideline."""
    r = f"{catalog}.{registry_schema}"
    return (
        f"CREATE OR REPLACE VIEW {r}.prevalidation_latest AS\n"
        "WITH latest AS (\n"
        "    SELECT run_id, row_number() OVER (\n"
        "        PARTITION BY model_key, model_version, guideline ORDER BY finished_at DESC) AS rn\n"
        f"    FROM {r}.prevalidation_runs WHERE status = 'succeeded'\n"
        ")\n"
        "SELECT f.*\n"
        f"FROM {r}.prevalidation_findings f\n"
        "JOIN latest l ON l.run_id = f.run_id AND l.rn = 1"
    )

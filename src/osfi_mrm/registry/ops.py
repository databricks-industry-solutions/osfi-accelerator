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


RETIRE_REASONS = ("left_scope", "scope_removed")


def model_retire_statement(catalog: str, registry_schema: str) -> str:
    """INSERT that archives one model into ``retired_models`` before it is purged (E-23 3.6).

    Keeps the inventory row, the version history and the declared dependencies (lineage), so a
    decommissioned model stays on record. Append only; ``retired_models`` is never purged. Bind
    at execution: ``spark.sql(stmt, args={"model_key": key, "reason": "left_scope"})``.
    """
    r = f"{catalog}.{registry_schema}"
    return (
        f"INSERT INTO {r}.retired_models\n"
        "SELECT i.model_key, i.registered_model_name, i.model_version, i.champion_version,\n"
        "       i.model_type, i.owner, i.use_case, i.endpoint_name, i.registration_status,\n"
        "       i.details:risk_tier::string AS risk_tier, CAST(i.details AS STRING) AS details,\n"
        f"       (SELECT first(d.versions) FROM {r}.model_documentation d\n"
        "         WHERE d.model_key = :model_key) AS versions,\n"
        "       (SELECT to_json(collect_list(named_struct('edge_type', l.edge_type,\n"
        "               'target', l.target, 'provenance', l.provenance)))\n"
        f"          FROM {r}.lineage_edges l WHERE l.model_key = :model_key) AS lineage,\n"
        "       i.harvested_at AS last_harvested_at, current_timestamp() AS retired_at,\n"
        "       :reason AS reason\n"
        f"FROM {r}.model_inventory i\n"
        "WHERE i.model_key = :model_key"
    )


def history_statements(catalog: str, registry_schema: str) -> list[str]:
    """Append the current findings and scorecard to the history tables, with one timestamp."""
    r = f"{catalog}.{registry_schema}"
    findings = (
        f"INSERT INTO {r}.findings_history\n"
        "SELECT current_timestamp(), model_key, dimension, severity, message, rule_id,\n"
        f"       guideline, requirement FROM {r}.gap_findings"
    )
    scorecard = (
        f"INSERT INTO {r}.scorecard_history\n"
        "SELECT current_timestamp(), s.model_key, i.model_version, s.risk_tier,\n"
        "       i.details:status::string, s.gap_count, s.max_severity, st.signoff_state\n"
        f"FROM {r}.mrm_scorecard s\n"
        f"JOIN {r}.model_inventory i ON i.model_key = s.model_key\n"
        f"LEFT JOIN {r}.signoff_status st ON st.model_key = s.model_key"
    )
    return [findings, scorecard]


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
        "    i.details:risk_tier::string AS risk_tier,\n"
        "    i.details:materiality::string AS materiality,\n"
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
    ``approved`` / ``conditional`` / ``rejected``; ``pending`` with no approver decision;
    ``decommissioned`` for a model tagged ``mrm_status=decommissioned``; and ``review_due`` when
    an E-23 3.4 review trigger fires after approval. ``review_trigger`` names it:

    * ``overdue``: the decision's ``next_review_date`` has passed (scheduled periodic review);
    * ``breach``: a monitoring threshold (SQL alert) is breached;
    * ``data_changed``: the schemas of the model's lineage data tables changed since approval;
    * ``rating_changed``: the model's risk tier is no longer the rating the approver affirmed.

    ``rating_status`` is ``provisional`` (no approval yet), ``confirmed`` (the approver affirmed
    the current tier), or ``changed`` (2.1/2.2: the tier moved after approval).

    Sign-off data contract v0.1 (docs/signoff.md): ``stale`` when the approval's
    ``evidence_hash`` differs from the version's current hash in ``evidence_packs`` (both known),
    and ``open_conditions_overdue`` counts the approval's unmet ``signoff_conditions`` past due.
    """
    r = f"{catalog}.{registry_schema}"
    approved = "a.decision IN ('approve', 'condition')"
    return (
        f"CREATE OR REPLACE VIEW {r}.signoff_status AS\n"
        "WITH ranked AS (\n"
        "    SELECT *, row_number() OVER (\n"
        "        PARTITION BY model_key, model_version, role ORDER BY decided_at DESC) AS rn\n"
        f"    FROM {r}.signoff_decisions WHERE decision <> 'exempt'\n"
        "), base AS (\n"
        "SELECT\n"
        "    i.model_key,\n"
        "    i.model_version,\n"
        "    i.details:status::string AS status,\n"
        "    i.details:risk_tier::string AS risk_tier,\n"
        "    a.decision,\n"
        "    a.decided_by,\n"
        "    a.decided_at,\n"
        "    a.next_review_date,\n"
        "    a.conditions,\n"
        "    a.risk_rating AS confirmed_rating,\n"
        "    a.evidence_hash,\n"
        "    p.evidence_hash AS current_evidence_hash,\n"
        f"    coalesce({approved} AND a.evidence_hash IS NOT NULL AND p.evidence_hash IS NOT NULL\n"
        "             AND a.evidence_hash <> p.evidence_hash, false) AS stale,\n"
        "    (SELECT count(*) FROM "
        f"{r}.signoff_conditions c WHERE c.decision_id = a.decision_id\n"
        "        AND c.met_at IS NULL AND c.due_date < current_date()) AS open_conditions_overdue,\n"
        "    v.decision AS reviewer_decision,\n"
        "    v.decided_at AS reviewer_decided_at,\n"
        "    b.model_key IS NOT NULL AS breached,\n"
        "    CASE\n"
        f"        WHEN NOT coalesce({approved}, false) THEN NULL\n"
        "        WHEN a.next_review_date < current_date() THEN 'overdue'\n"
        "        WHEN b.model_key IS NOT NULL THEN 'breach'\n"
        "        WHEN a.data_fingerprint IS NOT NULL\n"
        "             AND NOT (a.data_fingerprint <=> i.details:data_fingerprint::string)\n"
        "             THEN 'data_changed'\n"
        "        WHEN a.risk_rating IS NOT NULL\n"
        "             AND NOT (lower(a.risk_rating) <=> lower(i.details:risk_tier::string))\n"
        "             THEN 'rating_changed'\n"
        "    END AS review_trigger\n"
        f"FROM {r}.model_inventory i\n"
        "LEFT JOIN ranked a ON a.model_key = i.model_key AND a.model_version <=> i.model_version\n"
        "    AND a.role = 'approver' AND a.rn = 1\n"
        "LEFT JOIN ranked v ON v.model_key = i.model_key AND v.model_version <=> i.model_version\n"
        "    AND v.role = 'reviewer' AND v.rn = 1\n"
        "LEFT JOIN (SELECT DISTINCT model_key FROM "
        f"{r}.gap_findings WHERE rule_id = 'e23.monitoring.breach') b\n"
        "    ON b.model_key = i.model_key\n"
        f"LEFT JOIN {r}.evidence_packs p ON p.model_key = i.model_key\n"
        "    AND p.model_version <=> i.model_version\n"
        ")\n"
        "SELECT\n"
        "    model_key, model_version,\n"
        "    CASE\n"
        "        WHEN status = 'decommissioned' THEN 'decommissioned'\n"
        "        WHEN decision IS NULL THEN 'pending'\n"
        "        WHEN decision = 'reject' THEN 'rejected'\n"
        "        WHEN stale THEN 'stale'\n"
        "        WHEN review_trigger IS NOT NULL THEN 'review_due'\n"
        "        WHEN decision = 'condition' THEN 'conditional'\n"
        "        ELSE 'approved'\n"
        "    END AS signoff_state,\n"
        "    decision, decided_by, decided_at, next_review_date, conditions,\n"
        "    reviewer_decision, reviewer_decided_at, breached, review_trigger,\n"
        "    confirmed_rating, evidence_hash, current_evidence_hash, open_conditions_overdue,\n"
        "    CASE WHEN confirmed_rating IS NULL THEN 'provisional'\n"
        "         WHEN lower(confirmed_rating) <=> lower(risk_tier) THEN 'confirmed'\n"
        "         ELSE 'changed' END AS rating_status\n"
        "FROM base"
    )


def model_facts_view_ddl(catalog: str, registry_schema: str) -> str:
    """CREATE OR REPLACE VIEW DDL for ``model_facts``: one row per model, flat and typed.

    The single fact source for the ``mrm_metrics`` metric view, the risk appetite limits and Genie
    (see ``osfi_mrm.appetite.limits.FACT_FIELDS``).
    """
    r = f"{catalog}.{registry_schema}"
    return (
        f"CREATE OR REPLACE VIEW {r}.model_facts AS\n"
        "WITH approver AS (\n"
        "    SELECT model_key, model_version, decision, residual_risk, decided_at,\n"
        "           row_number() OVER (PARTITION BY model_key, model_version\n"
        "                              ORDER BY decided_at DESC) AS rn\n"
        f"    FROM {r}.signoff_decisions WHERE role = 'approver' AND decision <> 'exempt'\n"
        "), g AS (\n"
        "    SELECT model_key, count_if(severity = 'high') AS high_findings, count(*) AS gap_count\n"
        f"    FROM {r}.gap_findings GROUP BY model_key\n"
        ")\n"
        "SELECT\n"
        "    i.model_key,\n"
        "    i.use_case,\n"
        "    lower(i.details:risk_tier::string) AS risk_tier,\n"
        "    coalesce(i.details:origin::string, 'unrecorded') AS origin,\n"
        "    i.model_type,\n"
        "    coalesce(i.details:status::string, 'active') AS status,\n"
        "    i.endpoint_name IS NOT NULL AS served,\n"
        "    s.signoff_state,\n"
        "    s.review_trigger,\n"
        "    s.rating_status,\n"
        "    CASE WHEN a.decision IN ('approve', 'condition') THEN a.residual_risk END AS residual_risk,\n"
        "    coalesce(s.decision IN ('approve', 'condition'), false) AS approved,\n"
        "    coalesce(s.decision = 'condition', false) AS conditional,\n"
        "    coalesce(s.review_trigger = 'overdue', false) AS overdue,\n"
        "    coalesce(s.breached, false) AS breached,\n"
        "    CASE WHEN s.decision = 'condition'\n"
        "         THEN datediff(current_date(), s.decided_at) END AS open_condition_days,\n"
        "    coalesce(g.high_findings, 0) AS high_findings,\n"
        "    coalesce(g.gap_count, 0) AS gap_count,\n"
        "    try_cast(i.details:exposure::string AS DOUBLE) AS exposure,\n"
        "    i.details:fallback::string IS NOT NULL AS has_fallback,\n"
        "    coalesce(i.details:alert_count::int, 0) AS alert_count\n"
        f"FROM {r}.model_inventory i\n"
        f"LEFT JOIN {r}.signoff_status s ON s.model_key = i.model_key\n"
        "LEFT JOIN approver a ON a.model_key = i.model_key\n"
        "    AND a.model_version <=> i.model_version AND a.rn = 1\n"
        "LEFT JOIN g ON g.model_key = i.model_key"
    )


# Governed model risk metrics (a UC metric view over model_facts): one definition for Genie, the
# executive dashboard, alerts and board reporting (E-23 1.2).
_METRICS_YAML = """version: 1.1
source: {r}.model_facts
comment: "Model risk metrics over the MRM inventory (OSFI E-23 1.2 reporting)."
dimensions:
  - name: Risk tier
    expr: risk_tier
  - name: Origin
    expr: origin
  - name: Model type
    expr: model_type
  - name: Lifecycle status
    expr: status
  - name: Sign-off state
    expr: signoff_state
  - name: Review trigger
    expr: review_trigger
  - name: Residual risk
    expr: residual_risk
  - name: Serving status
    expr: "CASE WHEN served THEN 'served' ELSE 'not served' END"
measures:
  - name: Models
    expr: COUNT(1)
  - name: Approved models
    expr: SUM(CASE WHEN approved THEN 1 ELSE 0 END)
  - name: Approval rate
    expr: SUM(CASE WHEN approved THEN 1 ELSE 0 END) / COUNT(1)
  - name: Models due for review
    expr: SUM(CASE WHEN review_trigger IS NOT NULL THEN 1 ELSE 0 END)
  - name: Overdue reviews
    expr: SUM(CASE WHEN overdue THEN 1 ELSE 0 END)
  - name: Breached models
    expr: SUM(CASE WHEN breached THEN 1 ELSE 0 END)
  - name: Conditional approvals
    expr: SUM(CASE WHEN conditional THEN 1 ELSE 0 END)
  - name: High residual risk models
    expr: SUM(CASE WHEN residual_risk = 'high' THEN 1 ELSE 0 END)
  - name: Vendor models
    expr: SUM(CASE WHEN origin = 'vendor' THEN 1 ELSE 0 END)
  - name: Served models
    expr: SUM(CASE WHEN served THEN 1 ELSE 0 END)
  - name: Open findings
    expr: SUM(gap_count)
  - name: High-severity findings
    expr: SUM(high_findings)
  - name: Exposure
    expr: SUM(exposure)
"""


def metrics_view_ddl(catalog: str, registry_schema: str) -> str:
    """CREATE OR REPLACE VIEW ... WITH METRICS for ``mrm_metrics`` (a Unity Catalog metric view)."""
    r = f"{catalog}.{registry_schema}"
    return (f"CREATE OR REPLACE VIEW {r}.mrm_metrics\nWITH METRICS\nLANGUAGE YAML\nAS $$\n"
            + _METRICS_YAML.format(r=r) + "$$")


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

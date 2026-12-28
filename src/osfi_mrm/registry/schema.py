"""Registry schema DDL for the MRM harvester.

Provides ``registry_ddl`` (pure, testable); ``osfi_mrm.registry.setup`` runs it.
"""

from __future__ import annotations


def registry_ddl(catalog: str, schema: str) -> list[str]:
    """Return the CREATE TABLE statements for the MRM registry.

    Parameters
    ----------
    catalog:
        Unity Catalog catalog name.
    schema:
        Schema (database) name inside the catalog.

    Returns
    -------
    list[str]
        ``CREATE TABLE IF NOT EXISTS … USING DELTA`` strings in this order:
        ``model_inventory``, ``lineage_edges``, ``monitoring_snapshots``,
        ``gap_findings``, ``harvest_scopes``, ``model_documentation``, ``rule_catalog``, ``rule_candidates``,
        ``signoff_decisions``, ``signoff_conditions``, ``signoff_submissions``, ``prevalidation_runs``,
        ``prevalidation_findings``, the history, appetite, consumer and retirement tables,
        ``evaluation_runs`` and ``signoff_conditions_met``.
        ``evidence_packs`` is not here: the accelerator only reads it
        (:func:`evidence_packs_placeholder_ddl`).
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
    analyzed_at TIMESTAMP,
    rule_id STRING,
    guideline STRING,
    requirement STRING
) USING DELTA""",
        (
            f"CREATE TABLE IF NOT EXISTS {catalog}.{schema}.harvest_scopes"
            " (scope STRING, active BOOLEAN, added_at TIMESTAMP, added_by STRING) USING DELTA"
        ),
        # One row per model: the evidence pack's narrative (descriptions, versions, run, notebook).
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.model_documentation (
    model_key STRING,
    model_version STRING,
    model_description STRING,
    version_description STRING,
    run_description STRING,
    model_tags STRING,
    version_tags STRING,
    versions STRING,
    params STRING,
    metrics STRING,
    run_tags STRING,
    notebook_path STRING,
    artifacts STRING,
    notebook STRING,
    data_dependencies STRING,
    errors STRING,
    harvested_at TIMESTAMP
) USING DELTA""",
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.rule_catalog (
    pack STRING,
    pack_version STRING,
    guideline STRING,
    rule_id STRING,
    dimension STRING,
    requirement STRING,
    requirement_title STRING,
    title STRING,
    status STRING,
    severities ARRAY<STRING>,
    citation STRING,
    source STRING,
    loaded_at TIMESTAMP,
    controls ARRAY<STRING>
) USING DELTA""",
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.rule_candidates (
    candidate_id STRING,
    pack STRING,
    guideline STRING,
    section STRING,
    element_ids ARRAY<BIGINT>,
    rule_id STRING,
    rule_json STRING,
    status STRING,
    validation_errors ARRAY<STRING>,
    dry_run_hits INT,
    proposed_by STRING,
    proposed_at TIMESTAMP,
    reviewed_by STRING,
    reviewed_at TIMESTAMP
) USING DELTA""",
        # Written by the sign-off workflow (not by the harvester): one row per decision.
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.signoff_decisions (
    decision_id STRING,
    model_key STRING,
    model_version STRING,
    role STRING,
    decision STRING,
    decided_by STRING,
    decided_at TIMESTAMP,
    rationale STRING,
    conditions ARRAY<STRING>,
    approved_uses ARRAY<STRING>,
    limitations ARRAY<STRING>,
    risk_rating STRING,
    evidence_pack_uri STRING,
    findings_snapshot STRING,
    rule_pack_version STRING,
    next_review_date DATE,
    residual_risk STRING,
    justification STRING,
    data_fingerprint STRING,
    evidence_hash STRING,
    evidence_format STRING,
    submitted_by STRING,
    identity_source STRING,
    source_system STRING
) USING DELTA TBLPROPERTIES ('delta.appendOnly' = 'true')""",
        # Sign-off data contract 0.3 (docs/signoff.md): one row per condition of an approver's
        # 'condition' decision, with an accountable owner and a due date. Never changed: marking
        # it met appends a row to signoff_conditions_met. The met_* columns hold only values
        # written in place by earlier versions.
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.signoff_conditions (
    condition_id STRING,
    decision_id STRING,
    description STRING,
    owner STRING,
    due_date DATE,
    met_at TIMESTAMP,
    met_by STRING,
    met_note STRING,
    met_op_id STRING
) USING DELTA TBLPROPERTIES ('delta.appendOnly' = 'true')""",
        # Sign-off data contract 0.3, process step 1 (Submit): one row per review request for a
        # registered version, written by the app with the verified requester. Append only. A
        # decision takes its submitted_by from the latest row for its exact version.
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.signoff_submissions (
    submission_id STRING,
    model_key STRING,
    model_version STRING,
    submitted_by STRING,
    submitted_at TIMESTAMP,
    note STRING,
    identity_source STRING,
    source_system STRING
) USING DELTA TBLPROPERTIES ('delta.appendOnly' = 'true')""",
        # Written by the optional pre-validation job: one row per model x guideline run.
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.prevalidation_runs (
    run_id STRING,
    model_key STRING,
    model_version STRING,
    guideline STRING,
    endpoint STRING,
    status STRING,
    error STRING,
    domains ARRAY<STRING>,
    verdict_counts STRING,
    summary STRING,
    notes STRING,
    started_at TIMESTAMP,
    finished_at TIMESTAMP
) USING DELTA""",
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.prevalidation_findings (
    run_id STRING,
    model_key STRING,
    model_version STRING,
    guideline STRING,
    domain STRING,
    section_id INT,
    section_title STRING,
    anchor STRING,
    requirement STRING,
    stage STRING,
    verdict STRING,
    evidence STRING,
    rationale STRING,
    next_step STRING,
    element_ids ARRAY<BIGINT>,
    cited BOOLEAN,
    assessed_at TIMESTAMP
) USING DELTA""",
        # Point-in-time history (E-23 1.2 reporting): appended by every gap analysis; never purged.
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.findings_history (
    snapshot_at TIMESTAMP,
    model_key STRING,
    dimension STRING,
    severity STRING,
    message STRING,
    rule_id STRING,
    guideline STRING,
    requirement STRING
) USING DELTA""",
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.scorecard_history (
    snapshot_at TIMESTAMP,
    model_key STRING,
    model_version STRING,
    risk_tier STRING,
    status STRING,
    gap_count BIGINT,
    max_severity STRING,
    signoff_state STRING
) USING DELTA""",
        # Risk appetite (E-23 1.2, 2.2): current status per limit and the models in its scope,
        # replaced by the refresh job's risk_appetite task.
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.appetite_status (
    appetite STRING,
    appetite_version STRING,
    limit_id STRING,
    title STRING,
    statement_ref STRING,
    measure STRING,
    operator STRING,
    threshold DOUBLE,
    mode STRING,
    actual DOUBLE,
    numerator BIGINT,
    denominator BIGINT,
    headroom DOUBLE,
    status STRING,
    breached_since TIMESTAMP,
    evaluated_at TIMESTAMP,
    committee_group STRING
) USING DELTA""",
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.appetite_scope (
    limit_id STRING,
    model_key STRING,
    matches BOOLEAN
) USING DELTA""",
        # Risk appetite (E-23 1.2, 2.2): written by the refresh job's risk_appetite task.
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.appetite_history (
    snapshot_at TIMESTAMP,
    appetite STRING,
    appetite_version STRING,
    limit_id STRING,
    title STRING,
    statement_ref STRING,
    measure STRING,
    operator STRING,
    threshold DOUBLE,
    mode STRING,
    actual DOUBLE,
    numerator BIGINT,
    denominator BIGINT,
    headroom DOUBLE,
    status STRING,
    breached_since TIMESTAMP
) USING DELTA""",
        # Who uses each model (E-23 3.6, 1.1): rebuilt by the refresh job's model_consumers task.
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.model_consumers (
    model_key STRING,
    consumer_type STRING,
    consumer STRING,
    via STRING,
    events BIGINT,
    last_seen TIMESTAMP,
    checked_at TIMESTAMP
) USING DELTA""",
        # Decommission record (E-23 3.6): a model's last inventory row, versions and lineage,
        # archived when it leaves scope. Append only; never purged.
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.retired_models (
    model_key STRING,
    registered_model_name STRING,
    model_version STRING,
    champion_version STRING,
    model_type STRING,
    owner STRING,
    use_case STRING,
    endpoint_name STRING,
    registration_status STRING,
    risk_tier STRING,
    details STRING,
    versions STRING,
    lineage STRING,
    last_harvested_at TIMESTAMP,
    retired_at TIMESTAMP,
    reason STRING
) USING DELTA""",
        # Performance assessments have independent history; refresh/pruning never rewrite it.
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.evaluation_runs (
    evaluation_id STRING,
    model_key STRING,
    model_version STRING,
    model_class STRING,
    serving_target STRING,
    model_owner STRING,
    run_id STRING,
    run_uri STRING,
    dataset_uri STRING,
    dataset_digest STRING,
    metrics STRING,
    artifacts STRING,
    thresholds STRING,
    outcome STRING,
    evaluator STRING,
    notes STRING,
    recorded_at TIMESTAMP,
    recorded_by STRING
) USING DELTA TBLPROPERTIES ('delta.appendOnly' = 'true')""",
        # Mark-met record of signoff_conditions: one appended row per request, written by the
        # app with the verified caller as met_by. The first row per condition (met_at, then
        # met_op_id) is the one that counts; readers ignore any later one.
        f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.signoff_conditions_met (
    condition_id STRING,
    met_at TIMESTAMP,
    met_by STRING,
    met_note STRING,
    met_op_id STRING
) USING DELTA TBLPROPERTIES ('delta.appendOnly' = 'true')""",
    ]


EVIDENCE_PACKS_COMMENT = (
    "Placeholder created by the OSFI MRM accelerator setup (sign-off data contract 0.3, section"
    " 3.3): the current evidence pack per model version, one row per build. The system that builds"
    " packs publishes it (the accelerator only reads it); a publisher may replace this table with"
    " its own table or view of the same name and columns.")


def evidence_packs_placeholder_ddl(catalog: str, schema: str) -> str:
    """CREATE TABLE for an empty ``evidence_packs`` placeholder in the accelerator's schema.

    Setup runs it only when the configured source is ``<registry>.evidence_packs`` and no object
    of that name exists, so an existing table or view (a publisher's, or one an older setup
    created) is never replaced, altered or commented. The comment is part of CREATE for the same
    reason. The accelerator never writes rows to it.
    """
    return f"""CREATE TABLE IF NOT EXISTS {catalog}.{schema}.evidence_packs (
    model_key STRING,
    model_version STRING,
    evidence_hash STRING,
    evidence_format STRING,
    pack_json STRING,
    evidence_pack_uri STRING,
    built_at TIMESTAMP
) USING DELTA
COMMENT '{EVIDENCE_PACKS_COMMENT}'"""


# Columns added after a table's first release, per table. ``run_setup`` adds any that an older
# registry lacks (Delta ADD COLUMNS), so an upgrade only needs the setup job re-run.
ADDED_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "signoff_decisions": [("residual_risk", "STRING"), ("justification", "STRING"),
                          ("data_fingerprint", "STRING"), ("evidence_hash", "STRING"),
                          ("evidence_format", "STRING"), ("submitted_by", "STRING"),
                          ("identity_source", "STRING"), ("source_system", "STRING")],
    "rule_catalog": [("controls", "ARRAY<STRING>")],
    "framework_requirements": [("reviewed_by", "STRING"), ("reviewed_at", "STRING")],
    # How attested_by was established and who wrote the row, as on signoff_decisions.
    "control_attestations": [("identity_source", "STRING"), ("source_system", "STRING")],
    # A unique id per mark-met request, so the app can tell its own UPDATE from a concurrent one.
    "signoff_conditions": [("met_op_id", "STRING")],
}


def add_column_statements(catalog: str, schema: str, table: str,
                          existing: set[str]) -> list[str]:
    """ALTER TABLE ... ADD COLUMNS for the columns of *table* missing from *existing*."""
    missing = [(c, t) for c, t in ADDED_COLUMNS.get(table, []) if c not in existing]
    if not missing:
        return []
    cols = ", ".join(f"{c} {t}" for c, t in missing)
    return [f"ALTER TABLE {catalog}.{schema}.{table} ADD COLUMNS ({cols})"]

from osfi_mrm.registry.schema import evidence_packs_placeholder_ddl, registry_ddl

TABLES = ["model_inventory", "lineage_edges", "monitoring_snapshots", "gap_findings",
          "harvest_scopes", "model_documentation", "rule_catalog", "rule_candidates", "signoff_decisions",
          "signoff_conditions", "signoff_submissions", "prevalidation_runs", "prevalidation_findings", "findings_history", "scorecard_history", "appetite_status", "appetite_scope", "appetite_history", "model_consumers", "retired_models", "evaluation_runs",
          "signoff_conditions_met"]


def test_ddl_covers_registry_tables_in_order():
    ddl = registry_ddl("c", "s")
    names = [stmt.split("c.s.")[1].split()[0] for stmt in ddl]
    assert names == TABLES
    assert [stmt[:len("CREATE TABLE IF NOT EXISTS c.s.")] for stmt in ddl] == [
        "CREATE TABLE IF NOT EXISTS c.s."] * len(TABLES)


def _columns(stmt: str) -> list[str]:
    """``name TYPE`` pairs of a CREATE TABLE, in declaration order."""
    body = stmt[stmt.index("(") + 1: stmt.rindex(")")]
    return [" ".join(c.split()) for c in body.split(",")]


def test_harvest_scopes_columns():
    stmt = registry_ddl("c", "s")[4]
    assert _columns(stmt) == ["scope STRING", "active BOOLEAN", "added_at TIMESTAMP",
                              "added_by STRING"]


def test_inventory_columns_in_order_with_variant_details():
    inv = registry_ddl("cat", "mrm_registry")[0]
    assert _columns(inv) == [
        "model_key STRING", "catalog STRING", "schema STRING", "use_case STRING",
        "registered_model_name STRING", "model_version STRING", "champion_version STRING",
        "model_type STRING", "owner STRING", "experiment_id STRING", "run_id STRING",
        "endpoint_name STRING", "inference_table STRING", "monitor_tables ARRAY<STRING>",
        "uc_functions ARRAY<STRING>", "registration_status STRING", "harvested_at TIMESTAMP",
        "details VARIANT",
    ]


def test_lineage_snapshot_and_gap_columns_in_order():
    _, edges, snaps, gaps, *_ = registry_ddl("cat", "mrm_registry")
    assert _columns(edges) == ["model_key STRING", "edge_type STRING", "target STRING",
                               "provenance STRING", "context STRING", "harvested_at TIMESTAMP"]
    assert _columns(snaps) == ["model_key STRING", "source STRING", "metric_name STRING",
                               "metric_value DOUBLE", "window_start TIMESTAMP",
                               "window_end TIMESTAMP", "harvested_at TIMESTAMP"]
    assert _columns(gaps) == ["model_key STRING", "dimension STRING", "severity STRING",
                              "message STRING", "detail STRING", "analyzed_at TIMESTAMP",
                              "rule_id STRING", "guideline STRING", "requirement STRING"]


def test_signoff_decisions_columns_use_e23_vocabulary():
    stmt = registry_ddl("c", "s")[TABLES.index("signoff_decisions")]
    cols = [c.split()[0] for c in _columns(stmt)]
    assert cols[:6] == ["decision_id", "model_key", "model_version", "role", "decision",
                        "decided_by"]
    for c in ("conditions", "approved_uses", "limitations", "risk_rating", "evidence_pack_uri",
              "findings_snapshot", "rule_pack_version", "next_review_date"):
        assert c in cols


def test_signoff_contract_03_columns_and_tables():
    """docs/signoff.md, sign-off data contract 0.3: the five decision columns added in 0.1, the
    conditions table, and evidence_packs kept out of the registry DDL (the accelerator reads it)."""
    ddl = registry_ddl("c", "s")
    cols = [c.split()[0] for c in _columns(ddl[TABLES.index("signoff_decisions")])]
    assert cols[-5:] == ["evidence_hash", "evidence_format", "submitted_by", "identity_source",
                         "source_system"]
    assert [c.split()[0] for c in _columns(ddl[TABLES.index("signoff_conditions")])] == [
        "condition_id", "decision_id", "description", "owner", "due_date", "met_at", "met_by",
        "met_note", "met_op_id"]
    assert not any("evidence_packs" in stmt for stmt in ddl)


def test_evidence_packs_placeholder_has_the_contract_columns_and_its_comment():
    stmt = evidence_packs_placeholder_ddl("c", "s")
    assert stmt.startswith("CREATE TABLE IF NOT EXISTS c.s.evidence_packs (")
    cols = stmt[stmt.index("(") + 1:stmt.index(") USING DELTA")]
    assert [" ".join(c.split()).split()[0] for c in cols.split(",")] == [
        "model_key", "model_version", "evidence_hash", "evidence_format", "pack_json",
        "evidence_pack_uri", "built_at"]
    # The comment is part of CREATE, so an existing object is never commented.
    assert "\nCOMMENT 'Placeholder" in stmt and "publisher may replace" in stmt

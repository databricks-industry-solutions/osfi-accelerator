from osfi_mrm.registry.schema import registry_ddl


def test_ddl_covers_five_tables_in_order():
    ddl = registry_ddl("c", "s")
    names = [stmt.split("c.s.")[1].split()[0] for stmt in ddl]
    assert names == [
        "model_inventory", "lineage_edges", "monitoring_snapshots", "gap_findings", "harvest_scopes",
    ]
    assert [stmt[:len("CREATE TABLE IF NOT EXISTS c.s.")] for stmt in ddl] == [
        "CREATE TABLE IF NOT EXISTS c.s."] * 5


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
    _, edges, snaps, gaps, _ = registry_ddl("cat", "mrm_registry")
    assert _columns(edges) == ["model_key STRING", "edge_type STRING", "target STRING",
                               "provenance STRING", "context STRING", "harvested_at TIMESTAMP"]
    assert _columns(snaps) == ["model_key STRING", "source STRING", "metric_name STRING",
                               "metric_value DOUBLE", "window_start TIMESTAMP",
                               "window_end TIMESTAMP", "harvested_at TIMESTAMP"]
    assert _columns(gaps) == ["model_key STRING", "dimension STRING", "severity STRING",
                              "message STRING", "detail STRING", "analyzed_at TIMESTAMP"]

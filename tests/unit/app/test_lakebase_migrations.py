"""Real PostgreSQL upgrade and retry contracts for the Lakebase sync worker."""

from __future__ import annotations

import os
import re
import uuid

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("sqlglot")

from mrm_app.lakebase_sync import OWNED, _migrate, synchronize
from mrm_app.sql import StatementError


@pytest.fixture
def pg():
    import psycopg
    from psycopg.rows import dict_row

    dsn = os.environ.get("MRM_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set MRM_TEST_POSTGRES_DSN for real PostgreSQL tests")
    schema = "migration_" + uuid.uuid4().hex[:12]
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            yield conn, schema
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")


class Source:
    def __init__(self):
        import sqlglot
        from sqlglot import exp

        from osfi_mrm.frameworks.store import framework_ddl
        from osfi_mrm.registry.schema import evidence_packs_placeholder_ddl, registry_ddl

        self.metadata = {}
        self.rows = {}
        self.calls = []
        self.fail_table = None
        for ddl in (
            registry_ddl("catalog", "registry")
            + framework_ddl("catalog", "registry")[1:]
            + [evidence_packs_placeholder_ddl("catalog", "registry")]
        ):
            parsed = sqlglot.parse_one(ddl, read="databricks")
            table = parsed.find(exp.Table).name
            self.metadata[table] = [
                {"col_name": c.name, "data_type": c.args["kind"].sql(dialect="databricks")}
                for c in parsed.find_all(exp.ColumnDef)
            ]
            self.rows[table] = []

    def run(self, query, params):
        self.calls.append((query, dict(params)))
        table = re.search(r"'\.([a-z_]+)'", query).group(1)
        if table not in self.metadata:
            raise StatementError("missing", "TABLE_OR_VIEW_NOT_FOUND")
        if query.startswith("DESCRIBE"):
            return self.metadata[table]
        if query.startswith("MERGE"):
            key = OWNED[table]
            row = next((r for r in self.rows[table] if r[key] == params[key]), None)
            if row is None:
                self.rows[table].append(dict(params))
            elif table == "signoff_conditions" and not row.get("met_at") and params["met_at"]:
                for field in ("met_at", "met_by", "met_note", "met_op_id"):
                    row[field] = params[field]
            return []
        if self.fail_table == table:
            raise StatementError("injected read failure", "UNAVAILABLE")
        return self.rows[table]


def test_additive_upgrade_preserves_data_and_rejects_type_changes(pg):
    conn, schema = pg
    conn.execute(f"CREATE TABLE {schema}.signoff_decisions (decision_id text)")
    conn.execute(f"INSERT INTO {schema}.signoff_decisions VALUES ('old')")
    columns = [
        ("decision_id", "string"),
        ("evidence_hash", "string"),
        ("decided_at", "timestamp"),
        ("conditions", "array<string>"),
    ]
    with conn.transaction():
        _migrate(conn, schema, "signoff_decisions", columns)
        _migrate(conn, schema, "signoff_decisions", columns)
    row = conn.execute(f"SELECT * FROM {schema}.signoff_decisions").fetchone()
    assert row == {
        "decision_id": "old",
        "evidence_hash": None,
        "decided_at": None,
        "conditions": None,
    }
    with pytest.raises(ValueError, match="Incompatible.*evidence_hash"), conn.transaction():
        _migrate(conn, schema, "signoff_decisions", [("evidence_hash", "int")])
    import psycopg

    with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
        conn.execute(f"INSERT INTO {schema}.signoff_decisions (decision_id) VALUES ('old')")


def test_duplicate_legacy_ids_fail_closed(pg):
    import psycopg

    conn, schema = pg
    conn.execute(f"CREATE TABLE {schema}.signoff_submissions (submission_id text)")
    conn.execute(f"INSERT INTO {schema}.signoff_submissions VALUES ('duplicate'), ('duplicate')")
    with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
        _migrate(conn, schema, "signoff_submissions", [("submission_id", "string")])


def test_sync_exports_after_migration_and_preserves_owned_rows_on_retry(pg):
    conn, schema = pg
    source = Source()
    # A pre-0.3 installation must gain all missing fields before selecting rows for export.
    conn.execute(f"CREATE TABLE {schema}.signoff_decisions (decision_id text)")
    conn.execute(f"INSERT INTO {schema}.signoff_decisions VALUES ('decision')")
    with conn.transaction():
        synchronize(source, conn, "catalog", "registry", schema)
    for table, key in OWNED.items():
        if table != "signoff_decisions":
            conn.execute(f"INSERT INTO {schema}.{table} ({key}) VALUES (%s)", (key,))
    conn.execute(
        f"UPDATE {schema}.signoff_conditions SET met_at=now(), met_by='owner', "
        "met_note='done', met_op_id='winning-operation'"
    )
    source.fail_table = "gap_findings"
    with pytest.raises(StatementError, match="injected"), conn.transaction():
        synchronize(source, conn, "catalog", "registry", schema)
    source.fail_table = None
    for _ in range(2):
        with conn.transaction():
            synchronize(source, conn, "catalog", "registry", schema)
    for table in OWNED:
        assert conn.execute(f"SELECT count(*) AS n FROM {schema}.{table}").fetchone()["n"] == 1
        assert len(source.rows[table]) == 1
    assert source.rows["signoff_conditions"][0]["met_op_id"] == "winning-operation"
    exports = [q for q, _ in source.calls if q.startswith("MERGE")]
    assert exports[-4].find("signoff_submissions") >= 0
    assert exports[-3].find("signoff_conditions") >= 0
    assert exports[-1].find("signoff_decisions") >= 0
    assert "t.met_at IS NULL AND s.met_at IS NOT NULL" in exports[-3]


def test_incompatible_type_aborts_before_remote_export(pg):
    conn, schema = pg
    source = Source()
    conn.execute(f"CREATE TABLE {schema}.control_attestations (attestation_id integer)")
    with pytest.raises(ValueError, match="Incompatible.*attestation_id"), conn.transaction():
        synchronize(source, conn, "catalog", "registry", schema)
    assert not any(q.startswith("MERGE") for q, _ in source.calls)


def test_configured_evidence_source_is_read_only_and_published_locally(pg):
    conn, schema = pg
    source = Source()
    source.metadata["external_packs"] = source.metadata.pop("evidence_packs")
    source.rows["external_packs"] = []
    with conn.transaction():
        synchronize(
            source,
            conn,
            "catalog",
            "registry",
            schema,
            evidence_packs_source="upstream.audit.external_packs",
        )
    reads = [(q, p) for q, p in source.calls if "external_packs" in q]
    assert len(reads) == 2
    assert all(p == {"catalog": "upstream", "schema": "audit"} for _, p in reads)
    assert all(q.startswith(("DESCRIBE", "SELECT")) for q, _ in reads)
    assert conn.execute(f"SELECT count(*) AS n FROM {schema}.evidence_packs").fetchone()["n"] == 0


def test_remote_mark_met_imports_once_and_stale_snapshots_cannot_clear_it(pg):
    import datetime as dt

    conn, schema = pg
    source = Source()
    with conn.transaction():
        synchronize(source, conn, "catalog", "registry", schema)
    conn.execute(f"INSERT INTO {schema}.signoff_conditions (condition_id) VALUES ('remote')")
    stamp = dt.datetime(2026, 12, 11, 12, 0)  # noqa: DTZ001 # PG timestamp is naive.
    source.rows["signoff_conditions"] = [
        {
            "condition_id": "remote",
            "met_at": stamp,
            "met_by": "remote-owner",
            "met_note": "completed",
            "met_op_id": "remote-operation",
        }
    ]
    with conn.transaction():
        synchronize(source, conn, "catalog", "registry", schema)
    row = conn.execute(f"SELECT * FROM {schema}.signoff_conditions").fetchone()
    assert (row["met_at"], row["met_by"], row["met_op_id"]) == (
        stamp,
        "remote-owner",
        "remote-operation",
    )
    # Simulate a stale read independently of the exporter. The local winning tuple survives.
    original_run = source.run

    def stale_read(query, params):
        result = original_run(query, params)
        if query.startswith("SELECT") and "'.signoff_conditions'" in query:
            return [{"condition_id": "remote"}]
        return result

    source.run = stale_read
    with conn.transaction():
        synchronize(source, conn, "catalog", "registry", schema)
    assert conn.execute(f"SELECT * FROM {schema}.signoff_conditions").fetchone() == row


def test_framework_views_are_live_after_local_attestation(pg):
    conn, schema = pg
    source = Source()
    source.rows["controls"] = [{"control_id": "C1", "title": "Upstream control"}]
    source.rows["model_inventory"] = [{"model_key": "snapshot.model", "model_version": "1"}]
    with conn.transaction():
        counts = synchronize(source, conn, "catalog", "registry", schema)
    assert "framework_requirements" in counts
    assert "control_status_history" in counts
    assert (
        conn.execute(f"SELECT state FROM {schema}.control_status").fetchone()["state"] == "pending"
    )
    conn.execute(
        f"INSERT INTO {schema}.control_attestations "
        "(attestation_id, model_key, control_id, status, attested_at) "
        "VALUES ('live', 'snapshot.model', 'C1', 'met', now())"
    )
    assert (
        conn.execute(f"SELECT state FROM {schema}.control_status").fetchone()["state"]
        == "evidenced"
    )


@pytest.mark.parametrize("missing", ["evidence_packs", *OWNED])
def test_missing_contract_sources_abort_before_export(pg, missing):
    conn, schema = pg
    source = Source()
    del source.metadata[missing]
    with pytest.raises(ValueError, match="Required.*unavailable"), conn.transaction():
        synchronize(source, conn, "catalog", "registry", schema)
    assert not any(q.startswith("MERGE") for q, _ in source.calls)

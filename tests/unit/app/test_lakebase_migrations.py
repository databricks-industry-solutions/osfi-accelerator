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
        if query.startswith("INSERT"):
            # Insert when absent (the export's NOT EXISTS guard); rows are never changed.
            key = OWNED[table]
            if not any(r[key] == params[key] for r in self.rows[table]):
                self.rows[table].append(dict(params))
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
        if table not in ("signoff_decisions", "signoff_conditions_met"):
            conn.execute(f"INSERT INTO {schema}.{table} ({key}) VALUES (%s)", (key,))
    conn.execute(
        f"INSERT INTO {schema}.signoff_conditions_met "
        "(condition_id, met_at, met_by, met_note, met_op_id) "
        "VALUES ('condition_id', now(), 'owner', 'done', 'winning-operation')"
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
    assert source.rows["signoff_conditions_met"][0]["met_op_id"] == "winning-operation"
    assert not source.rows["signoff_conditions"][0].get("met_at")  # the condition is unchanged
    exports = [q for q, _ in source.calls if q.startswith("INSERT")]
    assert exports[-5].find("signoff_submissions") >= 0
    assert exports[-4].find("'.signoff_conditions'") >= 0
    assert exports[-3].find("'.signoff_conditions_met'") >= 0
    assert exports[-1].find("signoff_decisions") >= 0
    assert all("WHERE NOT EXISTS" in q for q in exports)
    assert not any(q.lstrip().startswith(("MERGE", "UPDATE", "DELETE")) for q, _ in source.calls)


def test_incompatible_type_aborts_before_remote_export(pg):
    conn, schema = pg
    source = Source()
    conn.execute(f"CREATE TABLE {schema}.control_attestations (attestation_id integer)")
    with pytest.raises(ValueError, match="Incompatible.*attestation_id"), conn.transaction():
        synchronize(source, conn, "catalog", "registry", schema)
    assert not any(q.startswith("INSERT") for q, _ in source.calls)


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
    stamp = dt.datetime(2026, 12, 11, 12, 0)  # noqa: DTZ001 # PG timestamp is naive.
    met = {"condition_id": "remote", "met_by": "remote-owner", "met_note": "completed"}
    # Two remote appends for one condition (a warehouse race): both are imported, once each,
    # and the first valid one by (met_at, met_op_id) is the one every reader keeps.
    source.rows["signoff_conditions_met"] = [
        {**met, "met_at": stamp + dt.timedelta(seconds=1), "met_op_id": "late-operation"},
        {**met, "met_at": stamp, "met_op_id": "remote-operation"},
    ]
    for _ in range(2):
        with conn.transaction():
            synchronize(source, conn, "catalog", "registry", schema)
    rows = conn.execute(f"SELECT * FROM {schema}.signoff_conditions_met ORDER BY met_op_id"
                        ).fetchall()
    assert [r["met_op_id"] for r in rows] == ["late-operation", "remote-operation"]
    assert _pg_first_met(conn, schema) == {"remote": "remote-operation"}
    row = next(r for r in rows if r["met_op_id"] == "remote-operation")
    assert (row["met_at"], row["met_by"], row["met_op_id"]) == (
        stamp,
        "remote-owner",
        "remote-operation",
    )
    # Simulate a stale read independently of the exporter. The local winning tuple survives.
    original_run = source.run

    def stale_read(query, params):
        result = original_run(query, params)
        if query.startswith("SELECT") and "'.signoff_conditions_met'" in query:
            return []
        return result

    source.run = stale_read
    with conn.transaction():
        synchronize(source, conn, "catalog", "registry", schema)
    assert conn.execute(f"SELECT * FROM {schema}.signoff_conditions_met ORDER BY met_op_id"
                        ).fetchall() == rows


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
    assert not any(q.startswith("INSERT") for q, _ in source.calls)


# --- mark-met events: one rule, the same winner in both stores ------------------------------

_MET_COLS = ("condition_id", "met_at", "met_by", "met_note", "met_op_id")


def _sqlite_first_met(rows):
    """The shared rule on SQLite (the warehouse stand-in used by the view tests)."""
    import sqlite3

    from osfi_mrm.registry.ops import first_met_sql
    from osfi_mrm.registry.schema import registry_ddl
    from tests.unit.osfi_mrm.sqlite_registry import to_sqlite

    db = sqlite3.connect(":memory:")
    ddl = next(d for d in registry_ddl("cat", "reg") if ".signoff_conditions_met (" in d)
    db.execute(to_sqlite(ddl))
    db.executemany("INSERT INTO signoff_conditions_met VALUES (?, ?, ?, ?, ?)",
                   [tuple(None if r.get(c) is None else str(r[c]) for c in _MET_COLS)
                    for r in rows])
    return {r[0]: r[1] for r in db.execute(
        f"SELECT condition_id, met_op_id FROM {first_met_sql('signoff_conditions_met')} f")}


def _pg_first_met(conn, schema):
    from osfi_mrm.registry.ops import first_met_sql

    return {r["condition_id"]: r["met_op_id"] for r in conn.execute(
        f"SELECT condition_id, met_op_id FROM {first_met_sql(f'{schema}.signoff_conditions_met')} f")}


def test_both_stores_pick_the_same_first_valid_event_after_out_of_order_imports(pg):
    import datetime as dt

    conn, schema = pg
    t = dt.datetime(2026, 12, 11, 12, 0)  # naive, like a PG timestamp
    events = [
        # c1: a tie on met_at is broken by met_op_id in binary order ("a-z" < "aa").
        {"condition_id": "c1", "met_at": t, "met_by": "x", "met_note": "n", "met_op_id": "aa"},
        {"condition_id": "c1", "met_at": t, "met_by": "y", "met_note": "n", "met_op_id": "a-z"},
        # c2: an earlier event without an actor is not valid; the later valid one wins.
        {"condition_id": "c2", "met_at": t, "met_by": None, "met_note": "n", "met_op_id": "op-0"},
        {"condition_id": "c2", "met_at": t + dt.timedelta(minutes=1), "met_by": "y",
         "met_note": "n", "met_op_id": "op-9"},
        {"condition_id": "c2", "met_at": None, "met_by": "z", "met_note": "n", "met_op_id": "op-1"},
    ]
    source = Source()
    with conn.transaction():
        synchronize(source, conn, "catalog", "registry", schema)
    # Half the events arrive locally first, the rest from the warehouse in reverse order.
    for e in events[::2]:
        conn.execute(f"INSERT INTO {schema}.signoff_conditions_met "
                     "(condition_id, met_at, met_by, met_note, met_op_id) "
                     "VALUES (%(condition_id)s, %(met_at)s, %(met_by)s, %(met_note)s, %(met_op_id)s)",
                     e)
    source.rows["signoff_conditions_met"] = [dict(e) for e in events[1::2][::-1]]
    for _ in range(2):
        with conn.transaction():
            synchronize(source, conn, "catalog", "registry", schema)
    local = conn.execute(f"SELECT met_op_id FROM {schema}.signoff_conditions_met").fetchall()
    assert sorted(r["met_op_id"] for r in local) == sorted(e["met_op_id"] for e in events)
    assert sorted(r["met_op_id"] for r in source.rows["signoff_conditions_met"]) == sorted(
        e["met_op_id"] for e in events)
    expected = {"c1": "a-z", "c2": "op-9"}
    assert _pg_first_met(conn, schema) == expected
    assert _sqlite_first_met(source.rows["signoff_conditions_met"]) == expected


def test_legacy_completions_become_events_once_and_conditions_stay_unchanged(pg):
    import datetime as dt

    conn, schema = pg
    source = Source()
    with conn.transaction():
        synchronize(source, conn, "catalog", "registry", schema)
    t = dt.datetime(2026, 12, 1, 9, 0)  # naive, like a PG timestamp
    # Written in place by an earlier version: one with its operation id, one from before it.
    conn.execute(
        f"INSERT INTO {schema}.signoff_conditions (condition_id, met_at, met_by, met_note, met_op_id) "
        "VALUES ('c1', %s, 'checker', 'done', 'old-op'), ('c2', %s, 'checker', 'done', NULL), "
        "('c3', NULL, NULL, NULL, NULL)", (t, t))
    before = conn.execute(f"SELECT * FROM {schema}.signoff_conditions ORDER BY condition_id").fetchall()
    # The warehouse holds a conflicting legacy completion of c1 by someone else, earlier.
    source.rows["signoff_conditions_met"] = [
        {"condition_id": "c1", "met_at": t - dt.timedelta(hours=1), "met_by": "other",
         "met_note": "uc", "met_op_id": "uc-op"}]
    for _ in range(2):
        with conn.transaction():
            synchronize(source, conn, "catalog", "registry", schema)
    rows = conn.execute(f"SELECT * FROM {schema}.signoff_conditions_met "
                        "ORDER BY condition_id, met_op_id").fetchall()
    assert [(r["condition_id"], r["met_by"], r["met_at"], r["met_op_id"]) for r in rows] == [
        ("c1", "checker", t, "old-op"),
        ("c1", "other", t - dt.timedelta(hours=1), "uc-op"),
        ("c2", "checker", t, "legacy:c2:checker:" + str(int(t.replace(tzinfo=dt.UTC).timestamp() * 1_000_000))),
    ]
    assert conn.execute(f"SELECT * FROM {schema}.signoff_conditions ORDER BY condition_id"
                        ).fetchall() == before
    # Both stores hold both c1 completions and keep the same one: the earlier, by "other".
    assert len(source.rows["signoff_conditions_met"]) == 3
    assert _pg_first_met(conn, schema)["c1"] == "uc-op"
    assert _sqlite_first_met(source.rows["signoff_conditions_met"])["c1"] == "uc-op"

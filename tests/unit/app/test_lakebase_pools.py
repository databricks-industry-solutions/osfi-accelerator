"""Request leases, caller/SP separation, atomic workflows, and v0.3 Postgres SQL."""

import os
import uuid
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("psycopg")
pytest.importorskip("psycopg_pool")
pytest.importorskip("sqlglot")

from mrm_app import queries
from mrm_app.lakebase import LakebaseExecutor, LakebasePools, executor, postgres_sql, workflow
from mrm_app.sql import StatementError


@pytest.fixture
def settings():
    return SimpleNamespace(
        lakebase_schema="registry",
        lakebase_endpoint="projects/p/branches/b/endpoints/e",
        pghost="example.test",
        pgport=5432,
        pgdatabase="postgres",
        warehouse_id="w",
    )


class FakeConnection:
    def __init__(self, events, name):
        self.events, self.name = events, name
        self.description = None
        self.rowcount = 1

    def execute(self, sql, params=None):
        self.events.append((self.name, str(sql), params))
        return self

    @contextmanager
    def transaction(self):
        self.events.append((self.name, "begin", None))
        try:
            yield
        except BaseException:
            self.events.append((self.name, "rollback", None))
            raise
        else:
            self.events.append((self.name, "commit", None))


class FakePool:
    def __init__(self, events=None, name="reader"):
        self.events = events if events is not None else []
        self.conn = FakeConnection(self.events, name)
        self.closed = False
        self.close_count = 0

    def close(self):
        self.closed = True
        self.close_count += 1

    @contextmanager
    def connection(self):
        assert not self.closed
        yield self.conn


@pytest.fixture
def pools(settings, monkeypatch):
    pools = LakebasePools(settings, max_users=1)
    made = []

    def create(client, writer):
        pool = FakePool(name="writer" if writer else "reader")
        made.append(pool)
        return pool

    monkeypatch.setattr(pools, "_new_pool", create)
    pools.made = made
    return pools


def test_eviction_and_shutdown_wait_for_last_request_lease(pools):
    with pools.acquire(None, "a") as a:
        with pools.acquire(None, "a") as same:
            assert same is a
            with pools.acquire(None, "b") as b:
                assert not a.closed
                pools.close()
                assert not a.closed and not b.closed
            assert b.close_count == 1
        assert not a.closed
    assert a.close_count == 1
    with pytest.raises(RuntimeError, match="closed"), pools.acquire(None, "c"):
        pass


def test_old_executor_can_checkout_after_its_previous_pool_was_evicted(pools, settings):
    old = executor(None, settings, pools, "a")
    assert old.run(queries.MARK_CONDITION_MET, {}) == [{"num_affected_rows": 1}]
    with pools.acquire(None, "b"):
        assert pools.made[0].closed
    assert old.run(queries.MARK_CONDITION_MET, {}) == [{"num_affected_rows": 1}]
    assert len(pools.made) == 3


def test_exception_releases_retired_pool(pools):
    with pytest.raises(ValueError), pools.acquire(None, "a") as a:
        with pools.acquire(None, "b"):
            pass
        raise ValueError("abort request")
    assert a.close_count == 1


def test_reader_and_writer_do_not_share_pool(pools):
    client = object()
    with (
        pools.acquire(client, "token") as reader,
        pools.acquire(client, "token", writer=True) as writer,
    ):
        assert reader is not writer
        assert not reader.closed
    assert reader.closed


@pytest.mark.parametrize(
    "writer,client_id,expected",
    [
        (False, "app-id", "caller-one"),
        (True, "app-id", "app-id"),
        (True, None, "caller-one"),
    ],
)
def test_physical_connections_refresh_password_and_use_correct_role(
    settings, monkeypatch, writer, client_id, expected
):
    import psycopg
    import psycopg_pool

    captured = {}
    factory = Mock(side_effect=lambda **kwargs: captured.update(kwargs))
    factory.check_connection = psycopg_pool.ConnectionPool.check_connection
    monkeypatch.setattr(psycopg_pool, "ConnectionPool", factory)
    connect = Mock(return_value=object())
    monkeypatch.setattr(psycopg.Connection, "connect", connect)
    mint = Mock(side_effect=[SimpleNamespace(token="fresh-1"), SimpleNamespace(token="fresh-2")])
    me = Mock(return_value=SimpleNamespace(user_name="caller-one"))
    client = SimpleNamespace(
        config=SimpleNamespace(client_id=client_id),
        current_user=SimpleNamespace(me=me),
        postgres=SimpleNamespace(generate_database_credential=mint),
    )
    LakebasePools(settings)._new_pool(client, writer)
    cls = captured["connection_class"]
    cls.connect(**captured["kwargs"])
    cls.connect(**captured["kwargs"])
    assert [c.kwargs["password"] for c in connect.call_args_list] == ["fresh-1", "fresh-2"]
    assert all(
        c.kwargs["user"] == expected and c.kwargs["sslmode"] == "require"
        for c in connect.call_args_list
    )
    assert all(c.kwargs == {"endpoint": settings.lakebase_endpoint} for c in mint.call_args_list)
    if writer and client_id:
        me.assert_not_called()


def test_workflow_locks_before_checks_and_commits_all_writes(settings, monkeypatch):
    events = []
    pools = LakebasePools(settings, max_users=1)
    monkeypatch.setattr(
        pools,
        "_new_pool",
        lambda client, writer: FakePool(events, "writer" if writer else "reader"),
    )
    with workflow(object(), object(), settings, pools, "forwarded") as (reader, writer):
        reader.run(queries.MODEL_INVENTORY, {"model_key": "m"})
        writer.run(queries.INSERT_SIGNOFF, {})
        writer.run(queries.INSERT_CONDITIONS, {"rows": "[]"})
        assert not any(e[1] == "commit" for e in events)
    sql = [e[1] for e in events]
    lock = next(i for i, q in enumerate(sql) if "pg_advisory_xact_lock" in q)
    assert events[lock][2] == ("mrm-sync:registry",)
    assert lock < sql.index("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE READ ONLY")
    assert sum(name == "writer" and q.startswith("INSERT") for name, q, _ in events) == 2
    assert [(name, q) for name, q, _ in events if q == "commit"] == [
        ("reader", "commit"),
        ("writer", "commit"),
    ]


def test_failed_second_write_rolls_back_entire_workflow(settings, monkeypatch):
    import psycopg

    events = []
    pools = LakebasePools(settings)
    monkeypatch.setattr(
        pools,
        "_new_pool",
        lambda client, writer: FakePool(events, "writer" if writer else "reader"),
    )
    with (
        pytest.raises(StatementError) as err,
        workflow(object(), object(), settings, pools, "token") as (_reader, writer),
    ):
        writer.run(queries.INSERT_SIGNOFF, {})
        raise psycopg.errors.SerializationFailure("sensitive database detail")
    assert err.value.code == "40001"
    assert "sensitive" not in str(err.value)
    assert [(name, q) for name, q, _ in events if q == "rollback"] == [
        ("reader", "rollback"),
        ("writer", "rollback"),
    ]
    assert not any(q == "commit" for _, q, _ in events)


def test_bound_executor_uses_same_connection_and_json_safe_values():
    conn = Mock()
    conn.execute.return_value.description = ("column",)
    conn.execute.return_value.fetchall.return_value = [
        {
            "date": date(2026, 1, 1),
            "nested": [Decimal("1.25"), datetime(2026, 1, 1, 12, tzinfo=UTC)],
        }
    ]
    ex = LakebaseExecutor(None, "registry", None, connection=conn)
    assert ex.run(queries.WHOAMI, {}) == [
        {"date": "2026-01-01", "nested": [1.25, "2026-01-01T12:00:00+00:00"]}
    ]
    assert ex.run(queries.WHOAMI, {})
    assert conn.execute.call_count == 2


@pytest.mark.parametrize("count", [0, 1])
def test_conditional_update_preserves_affected_row_count(count):
    pool = FakePool()
    pool.conn.rowcount = count
    assert LakebaseExecutor(pool, "registry", None).run(queries.MARK_CONDITION_MET, {}) == [
        {"num_affected_rows": count}
    ]


def test_native_authority_uses_caller_and_unknown_sql_is_rejected():
    authority = Mock()
    authority.run.return_value = [{"member": True}]
    ex = LakebaseExecutor(None, "registry", authority)
    assert ex.run(queries.IS_GROUP_MEMBER, {"group_name": "reviewers"}) == [{"member": True}]
    with pytest.raises(StatementError, match="Unsupported"):
        ex.run("DELETE FROM arbitrary", {})


@pytest.mark.parametrize(
    "name", [n for n in queries.ALL if n not in ("IS_GROUP_MEMBER", "DESCRIBE_SCHEMA")]
)
def test_current_query_surface_has_no_spark_only_calls(name):
    import re

    sql = postgres_sql(queries.ALL[name], "selected")
    assert not re.search(r"\b(IDENTIFIER|INLINE|FROM_JSON|ARG_MAX)\s*\(", sql, re.IGNORECASE)


def test_evidence_source_maps_to_selected_postgres_schema():
    sql = postgres_sql(queries.EVIDENCE_PACK, "selected")
    assert '"selected"."evidence_packs"' in sql
    assert "IS NOT DISTINCT FROM" in sql
    assert "%(model_key)s" in sql


@pytest.fixture
def real_pg():
    dsn = os.environ.get("MRM_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set MRM_TEST_POSTGRES_DSN for real PostgreSQL contracts")
    import psycopg
    from psycopg.rows import dict_row

    schema = "lease_test_" + uuid.uuid4().hex[:12]
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            yield conn, schema
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")


def test_v03_views_conditions_and_evidence_execute_on_postgres(real_pg):
    import json

    import sqlglot

    from osfi_mrm.registry.ops import (
        prevalidation_latest_view_ddl,
        scorecard_view_ddl,
        signoff_status_view_ddl,
    )
    from osfi_mrm.registry.schema import evidence_packs_placeholder_ddl, registry_ddl

    conn, schema = real_pg
    for ddl in registry_ddl("catalog", schema) + [
        evidence_packs_placeholder_ddl("catalog", schema)
    ]:
        ddl = ddl.replace(f"catalog.{schema}.", f"{schema}.").replace(" USING DELTA", "")
        ddl = ddl.replace(" VARIANT", " JSON")
        ddl = ddl.replace(" TBLPROPERTIES ('delta.appendOnly' = 'true')", "")
        conn.execute(sqlglot.transpile(ddl, read="databricks", write="postgres")[0])
    for factory in (scorecard_view_ddl, signoff_status_view_ddl, prevalidation_latest_view_ddl):
        ddl = factory("catalog", schema).replace(f"catalog.{schema}.", f"{schema}.")
        conn.execute(postgres_sql(ddl, schema))
    ex = LakebaseExecutor(None, schema, None, connection=conn)
    ex.run(
        queries.INSERT_CONDITIONS,
        {
            "rows": json.dumps(
                [
                    {
                        "condition_id": "c",
                        "decision_id": "d",
                        "description": "test",
                        "owner": "caller",
                        "due_date": "2027-01-01",
                    }
                ]
            )
        },
    )
    params = {"condition_id": "c", "met_by": "caller", "met_note": "done", "met_op_id": "op"}
    assert ex.run(queries.MARK_CONDITION_MET, params) == [{"num_affected_rows": 1}]
    assert ex.run(queries.MARK_CONDITION_MET, params) == [{"num_affected_rows": 0}]
    # Marking met appends a row; readers take the first one and the condition row is unchanged.
    conn.execute(
        f"INSERT INTO {schema}.signoff_conditions_met VALUES "
        "('c', now() + interval '1 minute', 'late', 'late', 'late-op')"
    )
    conn.execute(f"INSERT INTO {schema}.signoff_decisions (decision_id, model_key) VALUES ('d', 'm')")
    (item,) = ex.run(queries.CONDITION_ITEM, {"condition_id": "c"})
    assert (item["met_by"], item["met_op_id"]) == ("caller", "op")
    (listed,) = ex.run(queries.MODEL_CONDITIONS, {"model_key": "m"})
    assert listed["met_by"] == "caller" and listed["met_note"] == "done" and not listed["overdue"]
    row = conn.execute(f"SELECT met_at FROM {schema}.signoff_conditions").fetchone()
    assert row["met_at"] is None
    conn.execute(
        f"INSERT INTO {schema}.evidence_packs "
        "(model_key, model_version, evidence_hash, built_at) "
        "VALUES ('m', NULL, 'old', '2026-01-01'), ('m', NULL, 'new', '2026-02-01')"
    )
    assert (
        ex.run(queries.EVIDENCE_PACK, {"model_key": "m", "model_version": None})[0]["evidence_hash"]
        == "new"
    )
    assert ex.run(queries.MODEL_SIGNOFF_STATUS, {"model_key": "m"}) == []


def test_real_workflow_holds_sync_lock_and_rolls_back_partial_write(real_pg, settings, monkeypatch):
    import psycopg_pool
    from psycopg.rows import dict_row

    conn, schema = real_pg
    settings.lakebase_schema = schema
    conn.execute(f"""CREATE TABLE {schema}.signoff_submissions (
        submission_id text, model_key text, model_version text, submitted_by text,
        submitted_at timestamp, note text, identity_source text, source_system text)""")
    pools = LakebasePools(settings)

    def create(client, writer):
        return psycopg_pool.ConnectionPool(
            os.environ["MRM_TEST_POSTGRES_DSN"],
            min_size=0,
            max_size=1,
            kwargs={"autocommit": True, "row_factory": dict_row},
        )

    monkeypatch.setattr(pools, "_new_pool", create)
    params = {
        "submission_id": "s",
        "model_key": "m",
        "model_version": None,
        "submitted_by": "caller",
        "note": "test",
        "identity_source": "verified",
    }
    key = (f"mrm-sync:{schema}",)
    try:
        with (
            pytest.raises(StatementError) as error,
            workflow(object(), object(), settings, pools, "token") as (reader, writer),
        ):
            assert not conn.execute(
                "SELECT pg_try_advisory_xact_lock(hashtext(%s)) AS ok", key
            ).fetchone()["ok"]
            assert reader.run(queries.LATEST_SUBMISSION, params) == []
            writer.run(queries.INSERT_SUBMISSION, params)
            assert writer.run(queries.LATEST_SUBMISSION, params)[0]["submission_id"] == "s"
            assert reader.run(queries.LATEST_SUBMISSION, params) == []
            # This second write fails because the conditions relation is absent.
            writer.run(queries.INSERT_CONDITIONS, {"rows": "[]"})
        assert error.value.code == "TABLE_OR_VIEW_NOT_FOUND"
        assert (
            conn.execute(f"SELECT count(*) AS n FROM {schema}.signoff_submissions").fetchone()["n"]
            == 0
        )
        assert conn.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s)) AS ok", key).fetchone()[
            "ok"
        ]
        with workflow(object(), object(), settings, pools, "token") as (_reader, writer):
            writer.run(queries.INSERT_SUBMISSION, params)
        assert (
            conn.execute(f"SELECT count(*) AS n FROM {schema}.signoff_submissions").fetchone()["n"]
            == 1
        )
    finally:
        pools.close()


def test_framework_views_roll_up_populated_and_unmapped_controls(real_pg):
    from osfi_mrm.frameworks.store import (
        control_status_view_ddl,
        framework_ddl,
        framework_status_view_ddl,
    )
    from osfi_mrm.registry.schema import registry_ddl

    conn, schema = real_pg
    for ddl in registry_ddl("catalog", schema) + framework_ddl("catalog", schema)[1:]:
        ddl = ddl.replace(f"catalog.{schema}.", f"{schema}.").replace(" USING DELTA", "")
        ddl = ddl.replace(" TBLPROPERTIES ('delta.appendOnly' = 'true')", "")
        ddl = ddl.replace(" VARIANT", " JSON")
        conn.execute(postgres_sql(ddl, schema))
    for factory in (control_status_view_ddl, framework_status_view_ddl):
        ddl = factory("catalog", schema).replace(f"catalog.{schema}.", f"{schema}.")
        conn.execute(postgres_sql(ddl, schema))
    conn.execute(
        f"INSERT INTO {schema}.model_inventory (model_key, model_version) VALUES ('m','1')"
    )
    for control in ("c1", "c2", "c3", "c4"):
        conn.execute(f"INSERT INTO {schema}.controls (control_id) VALUES (%s)", (control,))
    for rule, controls in [("b", ["c1", "c2"]), ("a", ["c1"]), ("pass", ["c4"])]:
        conn.execute(
            f"INSERT INTO {schema}.rule_catalog (rule_id, status, controls) "
            "VALUES (%s, 'active', %s)",
            (rule, controls),
        )
    for rule, severity in [("b", "warn"), ("a", "high"), ("b", "warn")]:
        conn.execute(
            f"INSERT INTO {schema}.gap_findings (model_key, rule_id, severity) "
            "VALUES ('m', %s, %s)",
            (rule, severity),
        )
    for requirement, controls in [
        ("gap", ["c1", "c2", "c3"]),
        ("pending", ["c3"]),
        ("evidenced", ["c4"]),
        ("empty", []),
        ("null", None),
    ]:
        conn.execute(
            f"INSERT INTO {schema}.framework_requirements "
            "(framework_id, requirement_id, controls) VALUES (%s, %s, %s)",
            ("f", requirement, controls),
        )
    rows = {
        r["requirement_id"]: r for r in conn.execute(f"SELECT * FROM {schema}.framework_status")
    }
    assert {key: row["status"] for key, row in rows.items()} == {
        "gap": "gap",
        "pending": "pending",
        "evidenced": "evidenced",
        "empty": "unmapped",
        "null": "unmapped",
    }
    assert rows["gap"]["failing_rules"] == ["a", "b"]
    assert rows["gap"]["failing_controls"] == ["c1", "c2"]
    assert rows["gap"]["pending_controls"] == ["c3"]
    assert rows["gap"]["max_severity"] == "high"
    assert rows["evidenced"]["failing_rules"] == []
    assert rows["empty"]["failing_controls"] == []
    conn.execute(
        f"INSERT INTO {schema}.control_attestations "
        "(model_key, control_id, status, attested_at) "
        "VALUES ('*', 'c3', 'met', current_timestamp)"
    )
    assert (
        conn.execute(
            f"SELECT status FROM {schema}.framework_status WHERE requirement_id = 'pending'"
        ).fetchone()["status"]
        == "evidenced"
    )

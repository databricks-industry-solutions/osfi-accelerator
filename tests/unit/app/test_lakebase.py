"""Lakebase dialect and opt-in real PostgreSQL contracts.

MRM_TEST_POSTGRES_DSN='host=/tmp/... dbname=postgres' pytest tests/unit/app/test_lakebase.py
"""

from __future__ import annotations

import os
import re
import uuid

import pytest

pytest.importorskip("sqlglot")

from mrm_app import queries
from mrm_app.lakebase import postgres_sql

LIVE_QUERIES = {
    name: q
    for name, q in queries.ALL.items()
    if not name.startswith("_") and name not in ("IS_GROUP_MEMBER", "DESCRIBE_SCHEMA")
}


def test_postgres_dialect_preserves_parameter_binding():
    q = postgres_sql(queries.MODEL_INVENTORY, "registry")
    assert "%(model_key)s" in q
    assert "IDENTIFIER" not in q
    assert "JSON_FORMAT" not in q
    assert "->>" in postgres_sql(
        queries.SCORECARD, "registry"
    ) or "JSON_EXTRACT_PATH_TEXT" in postgres_sql(queries.SCORECARD, "registry")


def test_postgres_rejects_unsafe_schema():
    with pytest.raises(Exception, match="identifier"):
        postgres_sql(queries.MODEL_INVENTORY, 'registry"; DROP SCHEMA public CASCADE; --')


@pytest.fixture(scope="module")
def pg():
    dsn = os.environ.get("MRM_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set MRM_TEST_POSTGRES_DSN for real PostgreSQL integration tests")
    psycopg = pytest.importorskip("psycopg")
    import sqlglot
    from psycopg.rows import dict_row

    from osfi_mrm.frameworks.store import (
        control_status_view_ddl,
        framework_ddl,
        framework_status_view_ddl,
    )
    from osfi_mrm.guidelines import table_ddl
    from osfi_mrm.registry.ops import (
        prevalidation_latest_view_ddl,
        scorecard_view_ddl,
        signoff_status_view_ddl,
    )
    from osfi_mrm.registry.schema import evidence_packs_placeholder_ddl, registry_ddl

    schema = "mrm_test_" + uuid.uuid4().hex[:12]
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            statements = (registry_ddl("catalog", schema) + table_ddl("catalog", schema)[1:]
                          + [evidence_packs_placeholder_ddl("catalog", schema)]
                          + framework_ddl("catalog", schema)[1:])
            for q in statements:
                q = q.replace(f"catalog.{schema}.", f"{schema}.").replace(" USING DELTA", "")
                q = q.replace(" VARIANT", " JSON")
                # Delta's append-only retention setting has no Postgres storage analogue.
                q = q.replace(" TBLPROPERTIES ('delta.appendOnly' = 'true')", "")
                conn.execute(sqlglot.transpile(q, read="databricks", write="postgres")[0])
            conn.execute(f"""CREATE TABLE {schema}.tier_policy (
                tier text, reviewer_group text, approver_group text, security_group text,
                review_interval_days int, security_attestation text)""")
            conn.execute(f"""CREATE TABLE {schema}.coverage_gaps (
                model_name text, catalog text, schema text, owner text, comment text,
                reason text, checked_at timestamp)""")
            conn.execute(f"""CREATE TABLE {schema}.guideline_sections (
                guideline text, section_id int, section_title text, section_page int,
                first_element_id int, last_element_id int, n_elements int)""")
            for view in (
                scorecard_view_ddl,
                signoff_status_view_ddl,
                prevalidation_latest_view_ddl,
                control_status_view_ddl,
                framework_status_view_ddl,
            ):
                q = view("catalog", schema).replace(f"catalog.{schema}.", f"{schema}.")
                conn.execute(postgres_sql(q, schema))
            yield conn, schema
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.mark.parametrize("name", LIVE_QUERIES)
def test_every_app_query_executes_on_postgres(pg, name):
    conn, schema = pg
    params = {key: None for key in re.findall(r":([A-Za-z_]\w*)", LIVE_QUERIES[name])}
    params.update(
        decision_id=str(uuid.uuid4()),
        conditions="[]",
        approved_uses="[]",
        limitations="[]",
        element_id=1,
        guideline="test",
        phrase="test",
        model_key="test.model",
        model_version="1",
        next_review_date="2099-01-01",
    )
    conn.execute(postgres_sql(LIVE_QUERIES[name], schema), params)


def test_approval_and_remediation_views_update_immediately(pg):
    conn, schema = pg
    key = "live.model"
    conn.execute(
        f"""INSERT INTO {schema}.model_inventory (model_key, model_version, details)
        VALUES (%s, '1', %s::json)""",
        (key, '{"risk_tier":"high","status":"active"}'),
    )

    def state():
        return conn.execute(
            f"SELECT signoff_state FROM {schema}.signoff_status WHERE model_key=%s", (key,)
        ).fetchone()["signoff_state"]

    assert state() == "pending"
    conn.execute(
        f"""INSERT INTO {schema}.signoff_decisions
        (decision_id, model_key, model_version, role, decision, decided_by, decided_at,
         next_review_date, risk_rating)
        VALUES (%s, %s, '1', 'approver', 'approve', current_user, now(), '2099-01-01', 'high')""",
        (str(uuid.uuid4()), key),
    )
    assert state() == "approved"
    conn.execute(f"""INSERT INTO {schema}.appetite_status
        (limit_id, status, mode, breached_since) VALUES ('live_limit','breach','block',now() - interval '1 day')""")
    q = postgres_sql(queries.APPETITE_STATUS, schema)
    assert conn.execute(q, {}).fetchone()["blocking"] is True
    conn.execute(
        postgres_sql(queries.INSERT_REMEDIATION, schema),
        {
            "decision_id": str(uuid.uuid4()),
            "limit_id": "live_limit",
            "plan": "Mitigate",
            "due_date": "2099-01-01",
            "decided_by": "verified-reviewer",
            "identity_source": "app_proxy_header",
        },
    )
    assert conn.execute(q, {}).fetchone()["blocking"] is False


def test_postgres_json_and_latest_decision_semantics(pg):
    conn, schema = pg
    key = "json.model"
    conn.execute(
        f"""INSERT INTO {schema}.model_inventory (model_key, model_version, details)
        VALUES (%s, '3', %s::json)""",
        (key, '{"risk_tier":"medium","status":"active"}'),
    )
    model = conn.execute(
        postgres_sql(queries.MODEL_INVENTORY, schema), {"model_key": key}
    ).fetchone()
    import json

    assert json.loads(model["details"])["risk_tier"] == "medium"
    card = conn.execute(postgres_sql(queries.SCORECARD, schema), {}).fetchall()
    assert next(r for r in card if r["model_key"] == key)["risk_tier"] == "medium"
    conn.execute(f"""INSERT INTO {schema}.coverage_gaps (model_name) VALUES (%s)""", (key,))
    for days, actor in [(2, "older"), (1, "latest")]:
        conn.execute(
            f"""INSERT INTO {schema}.signoff_decisions
            (model_key, role, decision, decided_by, decided_at)
            VALUES (%s, 'approver', 'exempt', %s, now() - make_interval(days => %s))""",
            (key, actor, days),
        )
    coverage = conn.execute(postgres_sql(queries.COVERAGE_GAPS, schema), {}).fetchall()
    assert next(r for r in coverage if r["model_name"] == key)["exempted_by"] == "latest"


def test_postgres_insert_signoff_binds_identity_and_arrays(pg):
    conn, schema = pg
    params = {key: None for key in re.findall(r":([A-Za-z_]\w*)", queries.INSERT_SIGNOFF)}
    decision_id = str(uuid.uuid4())
    params.update(
        decision_id=decision_id,
        model_key="quoted';--",
        model_version="1",
        role="reviewer",
        decision="approve",
        conditions='["track drift"]',
        approved_uses="[]",
        limitations="[]",
        rationale="Review complete",
        decided_by="verified-reviewer",
        identity_source="app_proxy_header",
    )
    conn.execute(postgres_sql(queries.INSERT_SIGNOFF, schema), params)
    row = conn.execute(
        f"SELECT conditions, decided_by, model_key, current_user AS actor FROM {schema}.signoff_decisions WHERE decision_id=%s",
        (decision_id,),
    ).fetchone()
    assert row["conditions"] == ["track drift"]
    assert row["decided_by"] == "verified-reviewer"
    assert row["model_key"] == "quoted';--"


def test_executor_rejects_arbitrary_sql_without_touching_pool():
    from mrm_app.lakebase import LakebaseExecutor
    from mrm_app.sql import StatementError

    with pytest.raises(StatementError, match="Unsupported"):
        LakebaseExecutor(None, "registry", None).run("DELETE FROM model_inventory", {})


def test_executor_keeps_group_authority_in_caller_warehouse():
    from unittest.mock import Mock

    from mrm_app.lakebase import LakebaseExecutor

    authority = Mock()
    authority.run.return_value = [{"member": True}]
    result = LakebaseExecutor(None, "registry", authority).run(
        queries.IS_GROUP_MEMBER, {"group_name": "committee"}
    )
    assert result == [{"member": True}]
    authority.run.assert_called_once_with(queries.IS_GROUP_MEMBER, {"group_name": "committee"})


def test_executor_returns_json_safe_dates_and_numbers():
    import datetime as dt
    import json
    from decimal import Decimal

    from mrm_app.lakebase import json_value

    data = [
        {
            "at": dt.datetime(2026, 12, 10, 8, 30),  # noqa: DTZ001 # PG timestamp is naive.
            "date": dt.date(2027, 1, 1),
            "nested": [{"metric": Decimal("0.125")}],
        }
    ]
    result = json_value(data)
    assert result == [
        {"at": "2026-12-10T08:30:00", "date": "2027-01-01", "nested": [{"metric": 0.125}]}
    ]
    json.dumps(result)


class WarehouseSnapshot:
    """Warehouse-side test double; PG publication stays real."""

    def __init__(self):
        from tests.unit.app.test_lakebase_migrations import Source

        # Share contract 0.3/framework metadata and keyed insert-when-absent behavior with the
        # dedicated migration tests instead of maintaining a second schema fixture.
        self._source = Source()
        self.metadata = self._source.metadata
        self.rows = self._source.rows
        self.merges = []
        self.fail_table = None
        self.rows["model_inventory"] = [
            {"model_key": "sync.model", "model_version": "1", "details": '{"risk_tier":"high"}'}
        ]

    def run(self, q, params):
        from mrm_app.sql import StatementError

        table = re.search(r"'\.([a-z_]+)'", q).group(1)
        if q.startswith("SELECT") and table == self.fail_table:
            raise StatementError("Injected read failure", "UNAVAILABLE")
        result = self._source.run(q, params)
        if q.startswith("INSERT"):
            self.merges.append(dict(params))
        return result


def test_sync_preserves_local_decisions_and_retries_atomically(pg):
    conn, _ = pg
    from mrm_app.lakebase_sync import synchronize
    from mrm_app.sql import StatementError

    source = WarehouseSnapshot()
    schema = "mrm_sync_" + uuid.uuid4().hex[:12]
    try:
        with conn.transaction():
            counts = synchronize(source, conn, "catalog", "registry", schema)
        assert counts["model_inventory"] == 1
        decision_id = str(uuid.uuid4())
        conn.execute(
            f"""INSERT INTO {schema}.signoff_decisions
            (decision_id, model_key, model_version, role, decision, decided_at, decided_by)
            VALUES (%s, 'sync.model','1','reviewer','approve',now(),current_user)""",
            (decision_id,),
        )
        # A remote export succeeds before a later read fails: rollback must retain the
        # original published evidence and the interactive decision, then retry must dedupe.
        source.rows["model_inventory"] = [{"model_key": "new.model", "model_version": "2"}]
        source.fail_table = "gap_findings"
        with pytest.raises(StatementError, match="Injected"), conn.transaction():
            synchronize(source, conn, "catalog", "registry", schema)
        assert (
            conn.execute(f"SELECT model_key FROM {schema}.model_inventory").fetchone()["model_key"]
            == "sync.model"
        )
        assert (
            conn.execute(f"SELECT count(*) AS n FROM {schema}.signoff_decisions").fetchone()["n"]
            == 1
        )
        source.fail_table = None
        with conn.transaction():
            synchronize(source, conn, "catalog", "registry", schema)
        assert (
            conn.execute(f"SELECT model_key FROM {schema}.model_inventory").fetchone()["model_key"]
            == "new.model"
        )
        assert (
            conn.execute(f"SELECT count(*) AS n FROM {schema}.signoff_decisions").fetchone()["n"]
            == 1
        )
        assert len(source.rows["signoff_decisions"]) == 1
        assert [row["decision_id"] for row in source.merges] == [decision_id, decision_id]
    finally:
        conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")


def test_lakebase_settings_require_selected_endpoint():
    from mrm_app.settings import Settings, SettingsError

    env = {
        "MRM_CATALOG": "catalog",
        "DATABRICKS_WAREHOUSE_ID": "warehouse",
        "MRM_BACKEND": "lakebase",
    }
    with pytest.raises(SettingsError, match="LAKEBASE_ENDPOINT"):
        Settings.from_env(env)
    env.update(
        LAKEBASE_ENDPOINT="projects/project/branches/test/endpoints/primary",
        PGHOST="selected.example",
        PGDATABASE="selected_database",
    )
    s = Settings.from_env(env)
    assert s.backend == "lakebase"
    assert s.pgdatabase == "selected_database"
    env["LAKEBASE_ENDPOINT"] = "legacy-instance"
    with pytest.raises(SettingsError, match="Autoscaling"):
        Settings.from_env(env)


def test_lakebase_rejects_local_dev_without_forwarded_user():
    from mrm_app import create_app
    from mrm_app.settings import Settings

    app = create_app(
        Settings("catalog", "registry", "warehouse", local_dev=True, backend="lakebase"),
        client_factory=lambda token: object(),
    )
    response = app.test_client().get("/api/registry/overview")
    assert response.status_code == 401
    assert "forwarded user credential" in response.get_json()["message"]

"""Explicit, transactional UC <-> Lakebase synchronization.

Run after the registry refresh, using an explicitly selected workspace profile. Lakebase owns
interactive decisions; UC owns harvested evidence. Never overwrite local decisions with a
snapshot. A Postgres advisory lock serializes sync workers, and publication commits atomically.
"""

from __future__ import annotations

import argparse
import json
import re
from contextlib import contextmanager

from mrm_app.lakebase import postgres_sql
from mrm_app.settings import Settings, identifier
from mrm_app.sql import SqlExecutor, StatementError

LIVE_VIEWS = ("mrm_scorecard", "signoff_status", "prevalidation_latest")
TABLES = (
    "model_inventory",
    "evaluation_runs",
    "lineage_edges",
    "monitoring_snapshots",
    "gap_findings",
    "model_documentation",
    "rule_catalog",
    "rule_candidates",
    "signoff_decisions",
    "prevalidation_runs",
    "prevalidation_findings",
    "tier_policy",
    "coverage_gaps",
    "appetite_status",
    "appetite_scope",
    "appetite_history",
    "model_consumers",
    "retired_models",
    "guideline_catalog",
    "guideline_elements",
    "guideline_sections",
)


def pg_type(source_type):
    t = source_type.lower()
    simple = {
        "string": "text",
        "boolean": "boolean",
        "int": "integer",
        "bigint": "bigint",
        "double": "double precision",
        "float": "real",
        "date": "date",
        "timestamp": "timestamp",
        "timestamp_ntz": "timestamp",
        "variant": "json",
    }
    if t in simple:
        return simple[t]
    if t.startswith("array<") and t.endswith(">"):
        return pg_type(t[6:-1]) + "[]"
    if re.fullmatch(r"decimal\(\d+,\d+\)", t):
        return t.replace("decimal", "numeric")
    if t.startswith(("struct<", "map<")):
        return "json"
    raise ValueError(f"Unsupported registry type: {source_type}")


def _columns(source, table, params):
    rows = source.run(
        f"DESCRIBE TABLE IDENTIFIER(:catalog || '.' || :schema || '.{table}')", params
    )
    return [
        (identifier(r["col_name"], "registry column"), r["data_type"])
        for r in rows
        if r.get("col_name") and not r["col_name"].startswith("#")
    ]


def _adapt(value, dtype):
    from psycopg.types.json import Json

    if value is None:
        return None
    if pg_type(dtype) == "json":
        return Json(json.loads(value) if isinstance(value, str) else value)
    if dtype.lower().startswith("array<") and isinstance(value, str):
        return json.loads(value)
    return value


def synchronize(source, conn, catalog, schema, pg_schema):
    """Publish evidence and return local decisions to UC; retry safely after any failure.

    Caller owns the Postgres transaction. Missing optional UC tables remain unavailable; a
    failure reading a present table aborts the entire publication. No table/view drops occur.
    """
    from psycopg import sql

    from osfi_mrm.registry.ops import (
        prevalidation_latest_view_ddl,
        scorecard_view_ddl,
        signoff_status_view_ddl,
    )

    for value in (catalog, schema, pg_schema):
        identifier(value, "sync identifier")
    params = {"catalog": catalog, "schema": schema}
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"mrm-sync:{pg_schema}",))
    conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(pg_schema)))
    metadata = {}
    for table in TABLES:
        try:
            metadata[table] = _columns(source, table, params)
        except StatementError as e:
            if not e.missing_object:
                raise
            if table in (
                "model_inventory",
                "signoff_decisions",
                "gap_findings",
                "prevalidation_runs",
                "prevalidation_findings",
            ):
                raise
    # Create empty tables before exporting decisions, so the first run follows the same path.
    for table, columns in metadata.items():
        definitions = [
            sql.SQL("{} {}").format(sql.Identifier(name), sql.SQL(pg_type(dtype)))
            for name, dtype in columns
        ]
        if table == "signoff_decisions":
            definitions.append(sql.SQL("UNIQUE (decision_id)"))
        conn.execute(
            sql.SQL("CREATE TABLE IF NOT EXISTS {}.{} ({})").format(
                sql.Identifier(pg_schema), sql.Identifier(table), sql.SQL(", ").join(definitions)
            )
        )
    # UC MERGE is idempotent even when a prior attempt exported before a Postgres rollback.
    decisions = metadata["signoff_decisions"]
    local = conn.execute(
        sql.SQL("SELECT * FROM {}.signoff_decisions").format(sql.Identifier(pg_schema))
    ).fetchall()
    for row in local:
        names = [name for name, _ in decisions]
        values = []
        payload = dict(params)
        for name, dtype in decisions:
            value = row[name]
            payload[name] = json.dumps(value) if isinstance(value, (list, dict)) else value
            expr = f":{name}"
            if dtype.lower().startswith("array<"):
                expr = f"from_json(:{name}, '{dtype}')"
            elif dtype.lower() in ("timestamp", "timestamp_ntz", "date"):
                expr = f"CAST(:{name} AS {dtype})"
            values.append(f"{expr} AS `{name}`")
        source.run(
            "MERGE INTO IDENTIFIER(:catalog || '.' || :schema || '.signoff_decisions') t "
            f"USING (SELECT {', '.join(values)}) s ON t.decision_id = s.decision_id "
            f"WHEN NOT MATCHED THEN INSERT ({', '.join('`' + n + '`' for n in names)}) "
            f"VALUES ({', '.join('s.`' + n + '`' for n in names)})",
            payload,
        )
    counts = {}
    for table, columns in metadata.items():
        rows = source.run(
            f"SELECT * FROM IDENTIFIER(:catalog || '.' || :schema || '.{table}')", params
        )
        target = sql.SQL("{}.{}").format(sql.Identifier(pg_schema), sql.Identifier(table))
        if table != "signoff_decisions":
            # DELETE takes row locks; readers keep seeing the old committed snapshot.
            conn.execute(sql.SQL("DELETE FROM {}").format(target))
        insert = sql.SQL("INSERT INTO {} ({}) VALUES ({}){}").format(
            target,
            sql.SQL(",").join(sql.Identifier(n) for n, _ in columns),
            sql.SQL(",").join(sql.Placeholder() for _ in columns),
            sql.SQL(
                " ON CONFLICT (decision_id) DO NOTHING" if table == "signoff_decisions" else ""
            ),
        )
        with conn.cursor() as cur:
            cur.executemany(
                insert, [tuple(_adapt(row.get(n), t) for n, t in columns) for row in rows]
            )
        counts[table] = len(rows)
    # Views stay live: decisions and remediation changes appear on the next app read.
    for factory in (scorecard_view_ddl, signoff_status_view_ddl, prevalidation_latest_view_ddl):
        ddl = factory(catalog, schema).replace(f"{catalog}.{schema}.", f"{pg_schema}.")
        conn.execute(postgres_sql(ddl, pg_schema).replace("%%", "%"))
    conn.execute(
        sql.SQL(
            "CREATE INDEX IF NOT EXISTS mrm_decisions_model_idx ON "
            "{}.signoff_decisions(model_key, model_version, decided_at DESC)"
        ).format(sql.Identifier(pg_schema))
    )
    for table in (
        "model_inventory",
        "gap_findings",
        "evaluation_runs",
        "lineage_edges",
        "monitoring_snapshots",
        "model_documentation",
        "prevalidation_runs",
        "prevalidation_findings",
    ):
        if table not in metadata:
            continue
        conn.execute(
            sql.SQL("CREATE INDEX IF NOT EXISTS {} ON {}.{}(model_key)").format(
                sql.Identifier(f"mrm_{table}_model_idx"),
                sql.Identifier(pg_schema),
                sql.Identifier(table),
            )
        )
    return counts


@contextmanager
def connection(client, settings):
    import psycopg
    from psycopg.rows import dict_row

    token = client.postgres.generate_database_credential(endpoint=settings.lakebase_endpoint).token
    with psycopg.connect(
        host=settings.pghost,
        port=settings.pgport,
        dbname=settings.pgdatabase,
        user=client.current_user.me().user_name,
        password=token,
        sslmode="require",
        row_factory=dict_row,
        connect_timeout=10,
    ) as conn:
        yield conn


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True, help="Explicit Databricks CLI profile")
    args = parser.parse_args()
    from databricks.sdk import WorkspaceClient

    settings = Settings.from_env()
    if settings.backend != "lakebase":
        parser.error("Set MRM_BACKEND=lakebase and Lakebase connection variables")
    client = WorkspaceClient(profile=args.profile)
    source = SqlExecutor(client, settings.warehouse_id)
    with connection(client, settings) as conn:
        counts = synchronize(
            source, conn, settings.catalog, settings.schema, settings.lakebase_schema
        )
    print(json.dumps({"published_rows": counts}))


if __name__ == "__main__":
    main()

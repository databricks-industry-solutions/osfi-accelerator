"""Explicit, transactional UC <-> Lakebase synchronization.

Run after the registry refresh, using an explicitly selected workspace profile. Lakebase owns
interactive signoff records and attestations; UC owns harvested evidence. Never replace local
operational records with a snapshot. A Postgres advisory lock serializes sync workers, and publication commits atomically.
"""

from __future__ import annotations

import argparse
import json
import re
from contextlib import contextmanager

from mrm_app.lakebase import postgres_sql
from mrm_app.settings import Settings, identifier
from mrm_app.sql import SqlExecutor, StatementError

# Export prerequisites before decisions so remote approvals never precede their conditions.
# These tables are append-only in both directions: rows are inserted once, never changed.
OWNED = {
    "signoff_submissions": "submission_id",
    "signoff_conditions": "condition_id",
    # Keyed by operation: both stores hold every mark-met event, and every reader picks the
    # same one (osfi_mrm.registry.ops.first_met_sql).
    "signoff_conditions_met": "met_op_id",
    "control_attestations": "attestation_id",
    "signoff_decisions": "decision_id",
}

LIVE_VIEWS = (
    "mrm_scorecard",
    "signoff_status",
    "prevalidation_latest",
    "control_status",
    "framework_status",
)
TABLES = (
    "model_inventory",
    "evaluation_runs",
    "lineage_edges",
    "monitoring_snapshots",
    "gap_findings",
    "model_documentation",
    "rule_catalog",
    "rule_candidates",
    "signoff_submissions",
    "signoff_conditions",
    "signoff_conditions_met",
    "control_attestations",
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
    "controls",
    "framework_requirements",
    "control_status_history",
    "evidence_packs",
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


def _column_type(table, name, dtype):
    """The PostgreSQL column type. The mark-met key sorts byte-wise (C collation), as Spark
    sorts strings, so a tie on met_at is broken the same way in both stores."""
    if (table, name) == ("signoff_conditions_met", "met_op_id"):
        return 'text COLLATE "C"'
    return pg_type(dtype)


def _migrate(conn, pg_schema, table, columns):
    """Add nullable columns before export; never coerce existing operational data."""
    from psycopg import sql

    target = sql.SQL("{}.{}").format(sql.Identifier(pg_schema), sql.Identifier(table))
    conn.execute(
        sql.SQL("CREATE TABLE IF NOT EXISTS {} ({})").format(
            target,
            sql.SQL(", ").join(
                sql.SQL("{} {}").format(sql.Identifier(n), sql.SQL(_column_type(table, n, t)))
                for n, t in columns
            ),
        )
    )
    existing = {
        r["name"]: r["dtype"]
        for r in conn.execute(
            "SELECT a.attname AS name, format_type(a.atttypid, a.atttypmod) AS dtype "
            "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %s AND c.relname = %s AND a.attnum > 0 AND NOT a.attisdropped",
            (pg_schema, table),
        ).fetchall()
    }
    for name, dtype in columns:
        expected = pg_type(dtype)
        actual = existing.get(name)
        canonical = expected.replace("timestamp", "timestamp without time zone")
        if actual is not None and actual != canonical:
            raise ValueError(
                f"Incompatible Lakebase type for {table}.{name}: {actual}; expected {canonical}"
            )
        if actual is None:
            conn.execute(
                sql.SQL("ALTER TABLE {} ADD COLUMN {} {}").format(
                    target, sql.Identifier(name), sql.SQL(_column_type(table, name, dtype))
                )
            )
    if table in OWNED:
        key = OWNED[table]
        if key not in dict(columns):
            raise ValueError(f"Missing primary identifier: {table}.{key}")
        # Building the index also fails closed on legacy duplicate identifiers.
        conn.execute(
            sql.SQL("CREATE UNIQUE INDEX IF NOT EXISTS {} ON {} ({})").format(
                sql.Identifier(f"mrm_{table}_{key}_uidx"), target, sql.Identifier(key)
            )
        )


def _export(source, conn, params, pg_schema, table, columns):
    from psycopg import sql

    key = OWNED[table]
    local = conn.execute(
        sql.SQL("SELECT * FROM {}.{}").format(sql.Identifier(pg_schema), sql.Identifier(table))
    ).fetchall()
    names = [n for n, _ in columns]
    for row in local:
        if row[key] is None:
            raise ValueError(f"Missing primary identifier: {table}.{key}")
        payload = dict(params)
        values = []
        for name, dtype in columns:
            value = row[name]
            payload[name] = json.dumps(value) if isinstance(value, (list, dict)) else value
            expr = f":{name}"
            if pg_type(dtype) == "json" or dtype.lower().startswith("array<"):
                expr = f"from_json(:{name}, '{dtype}')"
            elif dtype.lower() in ("timestamp", "timestamp_ntz", "date"):
                expr = f"CAST(:{name} AS {dtype})"
            values.append(f"{expr} AS `{name}`")
        # Insert when absent; an existing row is never changed (the UC tables are append-only).
        target = f"IDENTIFIER(:catalog || '.' || :schema || '.{table}')"
        source.run(
            f"INSERT INTO {target} ({', '.join('`' + n + '`' for n in names)}) "
            f"SELECT {', '.join('s.`' + n + '`' for n in names)} "
            f"FROM (SELECT {', '.join(values)}) s "
            f"WHERE NOT EXISTS (SELECT 1 FROM {target} t WHERE t.{key} = s.{key})",
            payload,
        )


def synchronize(source, conn, catalog, schema, pg_schema, *, evidence_packs_source=None):
    """Publish evidence and export local signoff/attestation records; retry after failures.

    Caller owns the Postgres transaction. Missing optional UC tables remain unavailable; a
    failure reading a present table aborts the entire publication. No table/view drops occur.
    """
    from psycopg import sql

    from osfi_mrm.frameworks.store import control_status_view_ddl, framework_status_view_ddl
    from osfi_mrm.registry.ops import (
        legacy_met_backfill_sql,
        prevalidation_latest_view_ddl,
        scorecard_view_ddl,
        signoff_status_view_ddl,
    )

    for value in (catalog, schema, pg_schema):
        identifier(value, "sync identifier")
    params = {"catalog": catalog, "schema": schema}
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"mrm-sync:{pg_schema}",))
    conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(pg_schema)))
    packs = evidence_packs_source or f"{catalog}.{schema}.evidence_packs"
    if len(packs.split(".")) != 3:
        raise ValueError("Evidence packs source must be catalog.schema.table")
    for part in packs.split("."):
        identifier(part, "evidence packs source")
    metadata = {}
    for table in TABLES:
        try:
            metadata[table] = _columns(
                source,
                packs.split(".")[2] if table == "evidence_packs" else table,
                dict(zip(("catalog", "schema"), packs.split(".")[:2]))
                if table == "evidence_packs"
                else params,
            )
        except StatementError as e:
            if not e.missing_object:
                raise
            if table == "evidence_packs":
                raise ValueError(
                    f"Required read-only evidence packs source {packs} is unavailable; "
                    "configure MRM_EVIDENCE_PACKS to an existing contract 0.3 source"
                ) from e
            if table in OWNED:
                raise ValueError(
                    f"Required contract 0.3 table {catalog}.{schema}.{table} is unavailable; "
                    "run the registry/framework schema setup before synchronization"
                ) from e
            if table in (
                "model_inventory",
                "signoff_decisions",
                "gap_findings",
                "prevalidation_runs",
                "prevalidation_findings",
            ):
                raise
    # Validate every table before the first remote write.
    for table, columns in metadata.items():
        _migrate(conn, pg_schema, table, columns)
    # Completions an earlier version wrote in place locally become events (setup does the same
    # in UC) before export, so they reach the other store.
    conn.execute(legacy_met_backfill_sql(pg_schema, "postgres"))
    for table in OWNED:
        if table in metadata:
            _export(source, conn, params, pg_schema, table, metadata[table])
    counts = {}
    for table, columns in metadata.items():
        source_table = packs.split(".")[2] if table == "evidence_packs" else table
        read_params = (
            dict(zip(("catalog", "schema"), packs.split(".")[:2]))
            if table == "evidence_packs"
            else params
        )
        rows = source.run(
            f"SELECT * FROM IDENTIFIER(:catalog || '.' || :schema || '.{source_table}')",
            read_params,
        )
        if table in OWNED:
            # A row without its key cannot be deduplicated (NULLs never conflict): skip it.
            rows = [r for r in rows if r.get(OWNED[table]) is not None]
        target = sql.SQL("{}.{}").format(sql.Identifier(pg_schema), sql.Identifier(table))
        if table not in OWNED:
            # DELETE takes row locks; readers keep seeing the old committed snapshot.
            conn.execute(sql.SQL("DELETE FROM {}").format(target))
        insert = sql.SQL("INSERT INTO {} ({}) VALUES ({}){}").format(
            target,
            sql.SQL(",").join(sql.Identifier(n) for n, _ in columns),
            sql.SQL(",").join(sql.Placeholder() for _ in columns),
            sql.SQL((f" ON CONFLICT ({OWNED[table]}) DO NOTHING") if table in OWNED else ""),
        )
        with conn.cursor() as cur:
            cur.executemany(
                insert, [tuple(_adapt(row.get(n), t) for n, t in columns) for row in rows]
            )
        counts[table] = len(rows)
    # Views stay live: decisions, conditions and attestations affect the next app read.
    for factory in (
        scorecard_view_ddl,
        signoff_status_view_ddl,
        prevalidation_latest_view_ddl,
        control_status_view_ddl,
        framework_status_view_ddl,
    ):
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
            source,
            conn,
            settings.catalog,
            settings.schema,
            settings.lakebase_schema,
            evidence_packs_source=settings.evidence_packs,
        )
    print(json.dumps({"published_rows": counts}))


if __name__ == "__main__":
    main()

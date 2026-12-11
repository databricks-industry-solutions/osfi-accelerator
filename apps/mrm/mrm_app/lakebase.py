"""Caller-authorized Lakebase OLTP executor with bounded, process-local pools.

Readers connect as the caller using their forwarded SDK client. Writers connect as the app
service principal; workflow() coordinates caller checks and atomic app writes. The parent
verifies caller identity and supplies attribution. No result cache crosses caller boundaries.
"""

from __future__ import annotations

import hashlib
import re
import threading
from collections import OrderedDict
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache

from mrm_app import queries
from mrm_app.settings import SettingsError, identifier
from mrm_app.sql import SqlExecutor, StatementError

_TABLE = re.compile(r"IDENTIFIER\(:catalog \|\| '\.' \|\| :schema \|\| '\.([a-z_]+)'\)")


@lru_cache(maxsize=256)
def postgres_sql(statement: str, schema: str) -> str:
    """Port the app's fixed SQL surface; parameters remain driver-bound throughout."""
    import sqlglot

    identifier(schema, "MRM_LAKEBASE_SCHEMA")
    q = _TABLE.sub(lambda m: f'"{schema}"."{m[1]}"', statement)
    q = q.replace("IDENTIFIER(:evidence_packs)", f'"{schema}"."evidence_packs"')
    # Spark's INLINE(FROM_JSON(...)) is a table expansion, not a Postgres scalar.
    if statement == queries.INSERT_CONDITIONS:
        return (
            f'INSERT INTO "{schema}"."signoff_conditions" '
            "(condition_id, decision_id, description, owner, due_date, met_at, met_by, met_note) "
            "SELECT condition_id, decision_id, description, owner, due_date, met_at, met_by, "
            "met_note FROM json_to_recordset(CAST(%(rows)s AS json)) AS c("
            "condition_id text, decision_id text, description text, owner text, "
            "due_date date, met_at timestamp, met_by text, met_note text)"
        )
    # Databricks VARIANT string casts unquote strings; a JSON -> text cast does not.
    q = re.sub(r"([\w.]+):([a-z_]+)::string", r"\1 ->> '\2'", q)
    q = re.sub(
        r"from_json\(:(\w+), 'ARRAY<STRING>'\)",
        r"ARRAY(SELECT json_array_elements_text(CAST(:\1 AS JSON)))",
        q,
    )
    q = re.sub(r"to_json\((\w+)\)", r"CAST(\1 AS STRING)", q, flags=re.IGNORECASE)
    tree = sqlglot.parse_one(q, read="databricks")
    tree = tree.transform(_postgres_arrays)
    out = tree.sql(dialect="postgres", unsupported_level=sqlglot.ErrorLevel.RAISE)
    out = re.sub(r"ARG_MAX\(([^,()]+), ([^()]+)\)", r"(array_agg(\1 ORDER BY \2 DESC))[1]", out)
    # psycopg parses literal percent signs as placeholders when parameters are present.
    out = re.sub(r"%(?!\([A-Za-z_]\w*\)s)", "%%", out)
    return out


def _postgres_arrays(node):
    """Translate the fixed framework views' Spark arrays without losing empty groups.

    PostgreSQL cannot aggregate arrays of unequal dimensions. Flatten via JSON instead,
    preserving empty arrays and dropping nulls like Spark collect_list/collect_set.
    """
    import sqlglot
    from sqlglot import exp

    def pg(sql):
        return sqlglot.parse_one(sql, read="postgres")

    if (
        isinstance(node, exp.Select)
        and node.args.get("group") is not None
        and node.args["group"].args.get("all")
    ):
        node.set(
            "group",
            exp.Group(
                expressions=[
                    e.unalias().copy() for e in node.expressions if not e.find(exp.AggFunc)
                ]
            ),
        )
    if isinstance(node, exp.Array) and not node.expressions:
        return pg("ARRAY[]::text[]")
    if isinstance(node, exp.ArraySort) and isinstance(node.this, exp.ArrayUniqueAgg):
        value = node.this.this.sql(dialect="postgres")
        return pg(
            f"COALESCE(ARRAY_AGG(DISTINCT {value} ORDER BY {value}) "
            f"FILTER (WHERE {value} IS NOT NULL), ARRAY[]::text[])"
        )
    if isinstance(node, exp.ArrayUniqueAgg):
        value = node.this.sql(dialect="postgres")
        return pg(
            f"COALESCE(ARRAY_AGG(DISTINCT {value}) "
            f"FILTER (WHERE {value} IS NOT NULL), ARRAY[]::text[])"
        )
    if isinstance(node, exp.ArraySort):
        # array_sort(array_distinct(flatten(collect_list(cs.failing_rules))))
        distinct = node.this
        if (
            isinstance(distinct, exp.Anonymous)
            and distinct.name.lower() == "array_distinct"
            and len(distinct.expressions) == 1
            and isinstance(distinct.expressions[0], exp.Flatten)
            and isinstance(distinct.expressions[0].this, exp.ArrayAgg)
        ):
            value = distinct.expressions[0].this.this.sql(dialect="postgres")
            return pg(
                "ARRAY(SELECT DISTINCT element FROM jsonb_array_elements("
                f"COALESCE(JSONB_AGG(TO_JSONB({value})) "
                f"FILTER (WHERE {value} IS NOT NULL), '[]'::jsonb)) AS arrays(items) "
                "CROSS JOIN LATERAL jsonb_array_elements_text(arrays.items) AS items(element) "
                "WHERE element IS NOT NULL ORDER BY element)"
            )
    if isinstance(node, exp.ExplodeOuter):
        value = node.this.sql(dialect="postgres")
        return pg(
            f"UNNEST(CASE WHEN CARDINALITY({value}) > 0 THEN {value} ELSE ARRAY[NULL]::text[] END)"
        )
    return node


def json_value(value):
    """Match the warehouse's JSON-safe date/number representation for REST responses."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(v) for v in value]
    return value


@dataclass
class _PoolEntry:
    pool: object
    leases: int = 0
    retired: bool = False


class _ClientPool:
    """Compatibility adapter: even standalone executor calls lease before checkout."""

    def __init__(self, pools, client, token, writer=False):
        self.pools, self.client, self.token, self.writer = pools, client, token, writer

    @contextmanager
    def connection(self):
        with (
            self.pools.acquire(self.client, self.token, writer=self.writer) as pool,
            pool.connection() as conn,
        ):
            yield conn


class LakebasePools:
    """Bound cached pools; retired pools close only after their final request drains.

    The cache limit excludes retired pools still leased by active requests. Writer entries
    are separate from readers and use the app SDK client, never a forwarded credential.
    """

    def __init__(self, settings, max_users=32):
        if max_users < 1:
            raise ValueError("max_users must be positive")
        self.settings = settings
        self.max_users = max_users
        self._pools = OrderedDict()
        self._lock = threading.Lock()
        self._closed = False

    def _new_pool(self, client, writer):
        from psycopg import Connection
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        username = getattr(client.config, "client_id", None) if writer else None
        username = username or client.current_user.me().user_name
        if not username:
            raise SettingsError("Could not resolve the Lakebase role")
        s = self.settings

        def configure(conn):
            conn.execute("SET statement_timeout = '30s'")

        class OAuthConnection(Connection):
            @classmethod
            def connect(cls, conninfo="", **kwargs):
                kwargs["password"] = client.postgres.generate_database_credential(
                    endpoint=s.lakebase_endpoint
                ).token
                return super().connect(conninfo, **kwargs)

        return ConnectionPool(
            conninfo="",
            connection_class=OAuthConnection,
            kwargs={
                "host": s.pghost,
                "port": s.pgport,
                "dbname": s.pgdatabase,
                "user": username,
                "sslmode": "require",
                "connect_timeout": 10,
                "autocommit": True,
                "row_factory": dict_row,
            },
            min_size=0,
            max_size=2,
            max_idle=120,
            max_lifetime=1800,
            timeout=15,
            configure=configure,
            check=ConnectionPool.check_connection,
        )

    @contextmanager
    def acquire(self, client, token, writer=False):
        """Lease a pool for a whole request, including all validation and write calls.

        For writers pass the app's SDK client and token=None. Its refreshing SDK auth
        generates a new database password on each physical connection.
        """
        if not writer and not token:
            raise SettingsError("Lakebase requires a forwarded user credential")
        key = (
            ("writer", id(client))
            if writer
            else ("reader", hashlib.sha256(token.encode()).digest())
        )
        closing = []
        with self._lock:
            if self._closed:
                raise RuntimeError("Lakebase pools are closed")
            entry = self._pools.get(key)
            if entry is None:
                entry = _PoolEntry(self._new_pool(client, writer))
                self._pools[key] = entry
            self._pools.move_to_end(key)
            entry.leases += 1
            while len(self._pools) > self.max_users:
                _, old = self._pools.popitem(last=False)
                old.retired = True
                if not old.leases:
                    closing.append(old.pool)
        try:
            for pool in closing:
                pool.close()
            yield entry.pool
        finally:
            with self._lock:
                entry.leases -= 1
                close = entry.retired and entry.leases == 0
            if close:
                entry.pool.close()

    def for_client(self, client, token, writer=False):
        return _ClientPool(self, client, token, writer)

    def close(self):
        closing = []
        with self._lock:
            self._closed = True
            for entry in self._pools.values():
                entry.retired = True
                if not entry.leases:
                    closing.append(entry.pool)
            self._pools.clear()
        for pool in closing:
            pool.close()


@contextmanager
def _statement_errors():
    import psycopg

    try:
        yield
    except psycopg.Error as e:
        code = "PERMISSION_DENIED" if e.sqlstate == "42501" else e.sqlstate
        if e.sqlstate in ("42P01", "3F000"):
            code = "TABLE_OR_VIEW_NOT_FOUND"
        raise StatementError("Lakebase statement failed", code) from e


class LakebaseExecutor:
    def __init__(self, pool, schema: str, authority, *, connection=None):
        self.pool = pool
        self.schema = schema
        self.authority = authority
        self.connection = connection

    def run(self, statement: str, params: dict) -> list[dict]:
        # Account groups and UC schema metadata remain Databricks-native. These calls occur
        # on approval submission / first Genie access, never the ordinary page read path.
        if statement in (queries.IS_GROUP_MEMBER, queries.DESCRIBE_SCHEMA):
            return self.authority.run(statement, params)
        if statement not in queries.ALL.values():
            raise StatementError("Unsupported Lakebase statement", "UNSUPPORTED")
        with _statement_errors():
            context = (
                nullcontext(self.connection)
                if self.connection is not None
                else self.pool.connection()
            )
            with context as conn:
                cur = conn.execute(postgres_sql(statement, self.schema), params)
                if cur.description:
                    return json_value(cur.fetchall())
                return [{"num_affected_rows": cur.rowcount}] if cur.rowcount >= 0 else []

    @contextmanager
    def transaction(self, *, sync_lock=False, read_only=False):
        """Bind all calls to one SERIALIZABLE transaction. Do not nest on a bound executor.

        Use workflow() for separate caller-reader / service-principal-writer identities.
        A serialization failure (SQLSTATE 40001) requires retrying the entire workflow,
        including checks; individual statements must never be retried in isolation.
        """
        if self.connection is not None:
            raise RuntimeError("Executor already bound to a transaction")
        identifier(self.schema, "MRM_LAKEBASE_SCHEMA")
        with _statement_errors(), self.pool.connection() as conn, conn.transaction():
            conn.execute(
                "SET TRANSACTION ISOLATION LEVEL SERIALIZABLE" + (" READ ONLY" if read_only else "")
            )
            if sync_lock:
                conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtext(%s))", (f"mrm-sync:{self.schema}",)
                )
            yield LakebaseExecutor(self.pool, self.schema, self.authority, connection=conn)


def executor(client, settings, pools, token=None, *, writer=False):
    return LakebaseExecutor(
        pools.for_client(client, token, writer=writer),
        settings.lakebase_schema,
        SqlExecutor(client, settings.warehouse_id),
    )


@contextmanager
def workflow(client, writer_client, settings, pools, token):
    """Yield (caller_reader, app_writer) before identity verification or approval checks.

    Hold the same schema lock as sync for the entire workflow, including checks. Start
    the caller's stable snapshot only after acquiring that lock. All participating app
    writers must use this API; standalone writes do not participate in serialization.
    UC group checks remain caller-authorized live API calls, outside the PG snapshot.
    The parent must validate caller identity and supply attribution to writer statements.
    """
    schema = identifier(settings.lakebase_schema, "MRM_LAKEBASE_SCHEMA")
    with pools.acquire(writer_client, None, writer=True) as wp:
        writer = LakebaseExecutor(wp, schema, SqlExecutor(writer_client, settings.warehouse_id))
        with writer.transaction(sync_lock=True) as bound_writer, pools.acquire(client, token) as rp:
            reader = LakebaseExecutor(rp, schema, SqlExecutor(client, settings.warehouse_id))
            with reader.transaction(read_only=True) as bound_reader:
                yield bound_reader, bound_writer

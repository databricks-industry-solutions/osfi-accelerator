"""Caller-authorized Lakebase OLTP executor with bounded, process-local pools.

A caller connects as their own Postgres role, with a database credential minted by their
forwarded SDK client. Database GRANTs remain the final read/write authorization boundary.
No shared result cache or service-principal impersonation crosses user boundaries.
"""

from __future__ import annotations

import hashlib
import re
import threading
from collections import OrderedDict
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
    # Databricks VARIANT string casts unquote strings; a JSON -> text cast does not.
    q = re.sub(r"([\w.]+):([a-z_]+)::string", r"\1 ->> '\2'", q)
    q = re.sub(
        r"from_json\(:(\w+), 'ARRAY<STRING>'\)",
        r"ARRAY(SELECT json_array_elements_text(CAST(:\1 AS JSON)))",
        q,
    )
    q = re.sub(r"to_json\((\w+)\)", r"CAST(\1 AS STRING)", q, flags=re.IGNORECASE)
    q = re.sub(r"collect_set\((\w+)\)", r"array_agg(DISTINCT \1)", q)
    out = sqlglot.transpile(
        q, read="databricks", write="postgres", unsupported_level=sqlglot.ErrorLevel.RAISE
    )[0]
    out = re.sub(r"ARG_MAX\(([^,()]+), ([^()]+)\)", r"(array_agg(\1 ORDER BY \2 DESC))[1]", out)
    # psycopg parses literal percent signs as placeholders when parameters are present.
    out = re.sub(r"%(?!\([A-Za-z_]\w*\)s)", "%%", out)
    return out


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


class LakebasePools:
    """One bounded pool per forwarded credential; evictions close idle connections."""

    def __init__(self, settings, max_users=32):
        self.settings = settings
        self.max_users = max_users
        self._pools = OrderedDict()
        self._lock = threading.Lock()

    def for_client(self, client, token: str):
        from psycopg import Connection
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        key = hashlib.sha256(token.encode()).digest()
        with self._lock:
            if key in self._pools:
                self._pools.move_to_end(key)
                return self._pools[key]
            # Resolve identity through the authenticated API, never a forwarded email header.
            username = client.current_user.me().user_name
            if not username:
                raise SettingsError("Could not resolve the caller's Lakebase role")
            s = self.settings

            def configure(conn):
                conn.execute("SET statement_timeout = '30s'")

            class OAuthConnection(Connection):
                @classmethod
                def connect(cls, conninfo="", **kwargs):
                    # A fresh credential on every physical connection handles OAuth expiry.
                    kwargs["password"] = client.postgres.generate_database_credential(
                        endpoint=s.lakebase_endpoint
                    ).token
                    return super().connect(conninfo, **kwargs)

            pool = ConnectionPool(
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
            self._pools[key] = pool
            while len(self._pools) > self.max_users:
                _, old = self._pools.popitem(last=False)
                old.close()
            return pool

    def close(self):
        with self._lock:
            for pool in self._pools.values():
                pool.close()
            self._pools.clear()


class LakebaseExecutor:
    def __init__(self, pool, schema: str, authority):
        self.pool = pool
        self.schema = schema
        self.authority = authority

    def run(self, statement: str, params: dict) -> list[dict]:
        import psycopg

        # Account groups and UC schema metadata remain Databricks-native. These calls occur
        # on approval submission / first Genie access, never the ordinary page read path.
        if statement in (queries.IS_GROUP_MEMBER, queries.DESCRIBE_SCHEMA):
            return self.authority.run(statement, params)
        if statement not in queries.ALL.values():
            raise StatementError("Unsupported Lakebase statement", "UNSUPPORTED")
        try:
            with self.pool.connection() as conn:
                cur = conn.execute(postgres_sql(statement, self.schema), params)
                return json_value(cur.fetchall()) if cur.description else []
        except psycopg.Error as e:
            code = "PERMISSION_DENIED" if e.sqlstate == "42501" else e.sqlstate
            if e.sqlstate in ("42P01", "3F000"):
                code = "TABLE_OR_VIEW_NOT_FOUND"
            # Driver messages may contain data; preserve only the SQLSTATE.
            raise StatementError("Lakebase statement failed", code) from e


def executor(client, settings, pools, token):
    return LakebaseExecutor(
        pools.for_client(client, token),
        settings.lakebase_schema,
        SqlExecutor(client, settings.warehouse_id),
    )

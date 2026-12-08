"""The idempotency ledger in Lakebase Autoscaling (scale-to-zero Postgres).

Shared by the parse job and the deployed parse agent, so both read and write the same keys: a
document parsed by either is served to the other from the ledger.

First writer wins on every write (``INSERT ... ON CONFLICT DO NOTHING`` then read back), so
concurrent duplicates, retries and runtime recoveries all converge on the first stored value.
``LakebasePool`` connections return rows as dicts (psycopg ``dict_row``).
"""

from __future__ import annotations

import os

from databricks.sdk import WorkspaceClient
from psycopg.types.json import Jsonb

from osfi_mrm.frameworks.idempotent import LEDGER_DDL
from osfi_mrm.frameworks.idempotent import LEDGER_SCHEMA as S


class LakebaseLedger:
    """``osfi_mrm.frameworks.idempotent.Ledger`` backed by a Lakebase Autoscaling branch."""

    def __init__(self, project: str | None = None, branch: str | None = None,
                 workspace_client: WorkspaceClient | None = None):
        # Imported lazily: only jobs and apps that use the ledger install these.
        from databricks_ai_bridge.lakebase import LakebasePool  # rotating OAuth credentials

        self._jsonb = Jsonb

        self._pool = LakebasePool(project=project or os.environ["LEDGER_PROJECT"],
                                  branch=branch or os.environ["LEDGER_BRANCH"],
                                  workspace_client=workspace_client)

    def ensure_schema(self) -> None:
        with self._pool.connection() as conn:
            for stmt in LEDGER_DDL:
                conn.execute(stmt)

    def _one(self, sql: str, params: tuple):
        with self._pool.connection() as conn:
            return conn.execute(sql, params).fetchone()

    def get_result(self, key):
        row = self._one(f"SELECT framework_id, result, notes FROM {S}.parse_results "
                        "WHERE content_key = %s", (key,))
        return None if row is None else {"framework_id": row["framework_id"],
                                         "result": row["result"], "notes": row["notes"]}

    def put_result(self, key, framework_id, document, result, notes, invocation_id):
        with self._pool.connection() as conn:
            conn.execute(
                f"INSERT INTO {S}.parse_results (content_key, framework_id, document, result, "
                "notes, invocation_id) VALUES (%s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (content_key) DO NOTHING",
                (key, framework_id, document, self._jsonb(result), self._jsonb(notes), invocation_id))
        return self.get_result(key)

    def get_call(self, key):
        row = self._one(f"SELECT response FROM {S}.model_calls WHERE call_key = %s", (key,))
        return None if row is None else row["response"]

    def put_call(self, key, model, response, invocation_id):
        with self._pool.connection() as conn:
            conn.execute(
                f"INSERT INTO {S}.model_calls (call_key, model, response, invocation_id) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT (call_key) DO NOTHING",
                (key, model, response, invocation_id))
        return self.get_call(key)

    def log_attempt(self, key, invocation_id, attempt, outcome, made, reused):
        with self._pool.connection() as conn:
            conn.execute(
                f"INSERT INTO {S}.parse_attempts (content_key, invocation_id, attempt, outcome, "
                "model_calls_made, model_calls_reused) VALUES (%s, %s, %s, %s, %s, %s)",
                (key, invocation_id, attempt, outcome, made, reused))

    def attempts(self, key: str) -> list[dict]:
        """Every attempt recorded for a content key, oldest first (the audit the demo shows)."""
        with self._pool.connection() as conn:
            rows = conn.execute(
                f"SELECT invocation_id, attempt, outcome, model_calls_made, model_calls_reused, "
                f"at FROM {S}.parse_attempts WHERE content_key = %s ORDER BY id", (key,)).fetchall()
        return [{**r, "at": r["at"].isoformat()} for r in rows]

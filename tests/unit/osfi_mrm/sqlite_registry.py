"""Run the registry's sign-off views on SQLite, so tests check outcomes instead of SQL text.

The view and function DDL is Databricks SQL. :func:`to_sqlite` rewrites the few constructs it
uses that SQLite spells differently (VARIANT paths, ``<=>``, ``count_if``, ``current_date()``,
``datediff``, ``try_cast``); everything else (window functions, CTEs, CASE, correlated
subqueries) runs unchanged. The tables are created from ``registry_ddl`` itself.
"""

from __future__ import annotations

import json
import re
import sqlite3

from osfi_mrm.registry.functions import assistant_function_ddl
from osfi_mrm.registry.ops import model_facts_view_ddl, signoff_status_view_ddl
from osfi_mrm.registry.schema import evidence_packs_placeholder_ddl, registry_ddl

CATALOG, SCHEMA = "cat", "reg"
EXTERNAL = "pub.signoff.evidence_packs"  # an evidence_packs published outside the registry
_NAMES = {f"{CATALOG}.{SCHEMA}.": "", EXTERNAL: "ext_evidence_packs"}


def to_sqlite(sql: str) -> str:
    for name, local in _NAMES.items():
        sql = sql.replace(name, local)
    sql = sql.replace("CREATE OR REPLACE VIEW", "CREATE VIEW")
    sql = re.sub(r"\bUSING DELTA\b", "", sql)
    sql = re.sub(r"\s*TBLPROPERTIES\s*\([^)]*\)", "", sql)
    sql = re.sub(r"\bCOMMENT '(?:[^']|'')*'", "", sql)
    sql = re.sub(r"ARRAY<[^>]+>|VARIANT", "TEXT", sql)
    sql = re.sub(r"(\w+)\.details:(\w+)::int",
                 r"CAST(json_extract(\1.details, '$.\2') AS INTEGER)", sql)
    sql = re.sub(r"(\w+)\.details:(\w+)::string", r"json_extract(\1.details, '$.\2')", sql)
    sql = re.sub(r"datediff\(current_date\(\), ([\w.]+)\)",
                 r"CAST(julianday(date('now')) - julianday(\1) AS INTEGER)", sql)
    sql = sql.replace("current_date()", "date('now')")
    sql = re.sub(r"count_if\(([^()]*)\)", r"sum(CASE WHEN \1 THEN 1 ELSE 0 END)", sql)
    sql = sql.replace("try_cast(", "cast(").replace("AS DOUBLE)", "AS REAL)")
    return sql.replace("<=>", " IS ")


class Registry:
    """An in-memory registry with the sign-off tables, ``signoff_status`` and ``model_facts``.

    *evidence_packs* is ``None`` for the default ``<registry>.evidence_packs`` placeholder, or
    :data:`EXTERNAL` for a source published outside the registry schema.
    """

    def __init__(self, evidence_packs: str | None = None):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        for ddl in registry_ddl(CATALOG, SCHEMA):
            self.db.execute(to_sqlite(ddl))
        packs = to_sqlite(evidence_packs_placeholder_ddl(CATALOG, SCHEMA))
        if evidence_packs:
            packs = packs.replace("EXISTS evidence_packs", f"EXISTS {to_sqlite(evidence_packs)}")
        self.packs_table = to_sqlite(evidence_packs or f"{CATALOG}.{SCHEMA}.evidence_packs")
        self.db.execute(packs)
        self.db.execute(to_sqlite(signoff_status_view_ddl(CATALOG, SCHEMA, evidence_packs)))
        self.db.execute(to_sqlite(model_facts_view_ddl(CATALOG, SCHEMA)))
        self._n = 0

    # --- rows ------------------------------------------------------------------------------
    def _insert(self, table: str, row: dict) -> None:
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        values = [json.dumps(v) if isinstance(v, (dict, list)) else v for v in row.values()]
        self.db.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", values)

    def model(self, model_key="cat.s.credit", model_version="3", **details) -> None:
        details = {"risk_tier": "tier_1", **details}
        self._insert("model_inventory", {"model_key": model_key, "model_version": model_version,
                                         "details": details})

    def decision(self, decision="approve", role="approver", model_key="cat.s.credit",
                 model_version="3", decided_at=None, decision_id=None, **extra) -> str:
        self._n += 1
        decision_id = decision_id or f"d{self._n:03d}"
        self._insert("signoff_decisions", {
            "decision_id": decision_id, "model_key": model_key, "model_version": model_version,
            "role": role, "decision": decision, "decided_by": f"{role}-one",
            "decided_at": decided_at or f"2026-11-{self._n:02d} 10:00:00",
            "rationale": "r", "next_review_date": "2099-01-01", "risk_rating": "tier_1",
            "source_system": "mrm_app", **extra})
        return decision_id

    def pack(self, evidence_hash, model_key="cat.s.credit", model_version="3",
             built_at="2026-11-01 09:00:00") -> None:
        self._insert(self.packs_table, {"model_key": model_key, "model_version": model_version,
                                        "evidence_hash": evidence_hash, "built_at": built_at,
                                        "evidence_format": "rs.evidence.pack/1"})

    # --- reads -----------------------------------------------------------------------------
    def status(self, model_key="cat.s.credit") -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM signoff_status WHERE model_key = ?", (model_key,))]

    def state(self, model_key="cat.s.credit") -> str:
        (row,) = self.status(model_key)
        return row["signoff_state"]

    def facts(self, model_key="cat.s.credit") -> dict:
        (row,) = [dict(r) for r in self.db.execute(
            "SELECT * FROM model_facts WHERE model_key = ?", (model_key,))]
        return row

    def is_approved(self, model_key="cat.s.credit", model_version="3") -> bool:
        ddl = next(d for d in assistant_function_ddl(CATALOG, SCHEMA)
                   if ".is_approved(" in d.splitlines()[0])
        body = to_sqlite(ddl.split("\nRETURN ", 1)[1])
        body = body.replace("is_approved.model_key", ":model_key")
        body = body.replace("is_approved.model_version", ":model_version")
        (value,) = self.db.execute(f"SELECT {body}", {"model_key": model_key,
                                                      "model_version": model_version}).fetchone()
        return bool(value)

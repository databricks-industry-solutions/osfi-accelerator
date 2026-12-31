"""The contract folder (contracts/v0.3): generated schema, gate and conformance checks.

gate.sql and conformance.sql are portable SQL, so they run here unchanged in SQLite against the
synthetic fixtures. This tests the same text other systems install.
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contracts" / "v0.3"
FIXTURES = CONTRACT / "fixtures"
sys.path.insert(0, str(ROOT / "scripts"))

from export_contracts import contract_schema_sql

PREFIX = "{catalog}.{schema}."


def _load(name: str):
    return json.loads((FIXTURES / name).read_text())


def _db(decisions, packs=(), conditions=()) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.execute("""CREATE TABLE signoff_decisions (decision_id, model_key, model_version, role,
        decision, decided_by, decided_at, rationale, evidence_hash, evidence_format, submitted_by,
        identity_source, source_system)""")
    db.execute("""CREATE TABLE evidence_packs (model_key, model_version, evidence_hash,
        evidence_format, built_at)""")
    db.execute("""CREATE TABLE signoff_conditions (condition_id, decision_id, description, owner,
        due_date, met_at, met_by, met_note)""")
    for table, rows in (("signoff_decisions", decisions), ("evidence_packs", packs),
                        ("signoff_conditions", conditions)):
        for r in rows:
            cols = ", ".join(r)
            db.execute(f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(r))})",
                       list(r.values()))
    return db


def _select(sql_file: str) -> str:
    """The SELECT of a CREATE OR REPLACE VIEW file, with the location prefix removed."""
    sql = (CONTRACT / sql_file).read_text().replace(PREFIX, "")
    body = re.split(r"CREATE OR REPLACE VIEW \S+ AS\s*", sql, maxsplit=1)[1]
    return body.strip().rstrip(";")


def _checks() -> dict[str, str]:
    sql = (CONTRACT / "conformance.sql").read_text().replace(PREFIX, "")
    out = {}
    for block in re.split(r"^-- check: ", sql, flags=re.MULTILINE)[1:]:
        name = block.split()[0]
        query = "\n".join(line for line in block.splitlines()[1:] if not line.startswith("--"))
        out[name] = query.strip().rstrip(";")
    return out


def test_schema_sql_matches_setup_code():
    assert (CONTRACT / "schema.sql").read_text() == contract_schema_sql(), (
        "contracts/v0.3/schema.sql is out of date: run scripts/export_contracts.py")


def test_schema_sql_has_the_contract_columns():
    sql = (CONTRACT / "schema.sql").read_text()
    for col in ("evidence_hash", "evidence_format", "submitted_by", "identity_source",
                "source_system", "decided_by", "rationale"):
        assert re.search(rf"^\s+{col} STRING", sql, re.MULTILINE), col
    for table in ("signoff_decisions", "signoff_conditions", "signoff_submissions",
                  "evidence_packs"):
        assert f"{PREFIX}{table} (" in sql


def test_gate_matches_expected_fixtures():
    db = _db(_load("signoff_decisions.json"), _load("evidence_packs.json"))
    got = {f"{k}|{v}": bool(a) for k, v, a in
           db.execute(f"SELECT model_key, model_version, contract_approved FROM ({_select('gate.sql')})")}
    assert got == _load("expected_gate.json")


@pytest.mark.parametrize("name", sorted(_checks()))
def test_conforming_fixtures_pass_every_check(name):
    db = _db(_load("signoff_decisions.json"), _load("evidence_packs.json"))
    assert db.execute(_checks()[name]).fetchall() == []


@pytest.mark.parametrize("name", sorted(_checks()))
def test_each_check_flags_its_nonconforming_row(name):
    bad = _load("nonconforming.json")
    db = _db(bad["signoff_decisions"], conditions=bad["signoff_conditions"])
    flagged = sorted({row[1] for row in db.execute(_checks()[name])})
    assert flagged == bad["expected"][name]


def test_every_check_has_a_nonconforming_fixture():
    assert set(_checks()) == set(_load("nonconforming.json")["expected"])


def test_vocab_maps_fsi_mrm_verdicts_like_the_agent():
    from mrm_agent import domains
    from mrm_agent.engine import _ALIASES

    rows = re.findall(r"\('(\w+)', '(\w+)', '(\w+)'\)", (CONTRACT / "vocab.sql").read_text())
    verdicts = {alias: canon for kind, alias, canon in rows if kind == "verdict"}
    assert set(verdicts.values()) == set(domains.VERDICTS)
    for alias, canon in verdicts.items():
        assert _ALIASES.get(alias, alias) == canon

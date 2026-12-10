"""Risk appetite limits: load, validate and measure them against ``model_facts``.

An appetite statement (one YAML file per statement in ``statements/``) turns the board's published
model risk appetite into limits. Each limit counts models in ``model_facts`` matching a ``scope``
and ``match`` condition (the same data-only DSL as the rule packs) and compares the count, or the
share of in-scope models, with a threshold. ``mode`` works like a serverless budget policy:
``alert`` notifies, ``block`` also refuses approvals of models in the limit's scope while it is
exceeded, until a remediation plan is recorded.
"""

from __future__ import annotations

import datetime as _dt
import functools
import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from osfi_mrm.rules import dsl

# The model_facts view (osfi_mrm.registry.ops.model_facts_view_ddl): one row per inventoried model.
FACT_FIELDS = {
    "model_key": "Registry model key",
    "use_case": "Business use case",
    "risk_tier": "Risk tier, lower case (tier_1, tier_2, tier_3)",
    "origin": "internal, vendor, open_source, third_party_data or unrecorded",
    "model_type": "Algorithmic family",
    "status": "active or decommissioned",
    "served": "True when the model has a serving endpoint",
    "signoff_state": "pending, approved, conditional, rejected, stale, review_due, decommissioned",
    "review_trigger": "overdue, breach, data_changed, rating_changed (or null)",
    "rating_status": "provisional, confirmed or changed",
    "residual_risk": ("Residual risk affirmed by the latest approver decision when it is approve"
                      " or condition: low, medium, high (or null)"),
    "approved": ("True when the version passes the deployment gate, as is_approved(): the latest"
                 " approver decision is approve or condition, its evidence hash equals the current"
                 " evidence pack hash, and it is not stale, due for review or decommissioned"),
    "conditional": "True when approved (as above) with conditions",
    "overdue": "True when the scheduled review date has passed",
    "breached": "True when a monitoring threshold (SQL alert) is breached",
    "open_condition_days": "Days since a conditional approval (null if not conditional)",
    "high_findings": "Open high-severity findings",
    "gap_count": "Open findings",
    "exposure": "Exposure from the mrm_exposure tag (number, optional)",
    "has_fallback": "True when a contingency (mrm_fallback) is recorded",
    "alert_count": "SQL alerts watching the model",
}
MEASURES = ("count", "share")
OPERATORS = {"lte": "≤", "lt": "<", "gte": "≥", "gt": ">", "eq": "="}
MODES = ("alert", "block")
_ID = re.compile(r"^[a-z][a-z0-9_]{2,60}$")


class AppetiteError(ValueError):
    """An appetite statement or limit failed validation."""


@dataclass(frozen=True)
class Limit:
    id: str
    title: str
    statement_ref: str
    measure: str
    operator: str
    threshold: float
    mode: str
    scope: dict | None = None
    match: dict | None = None


@dataclass(frozen=True)
class Appetite:
    appetite: str
    version: str
    title: str
    statement: str
    approved_on: str
    limits: tuple[Limit, ...]
    committee_group: str | None = None


def _field_ok(name: str) -> bool:
    return name in FACT_FIELDS


def _has_count(cond: Any) -> bool:
    if isinstance(cond, dict):
        return "count" in cond or any(_has_count(v) for v in cond.values())
    if isinstance(cond, list):
        return any(_has_count(c) for c in cond)
    return False


def parse_limit(raw: Any) -> Limit:
    if not isinstance(raw, dict):
        raise AppetiteError("a limit must be a mapping")
    lid = raw.get("id")
    w = f"limit {lid!r}"
    allowed = {"id", "title", "statement_ref", "measure", "scope", "match", "operator",
               "threshold", "mode"}
    if set(raw) - allowed:
        raise AppetiteError(f"{w}: unknown keys {sorted(set(raw) - allowed)}")
    if not isinstance(lid, str) or not _ID.fullmatch(lid):
        raise AppetiteError(f"{w}: id must match {_ID.pattern}")
    for key in ("title", "statement_ref"):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            raise AppetiteError(f"{w}: {key} is required")
    if raw.get("measure") not in MEASURES:
        raise AppetiteError(f"{w}: measure must be one of {MEASURES}")
    if raw.get("operator") not in OPERATORS:
        raise AppetiteError(f"{w}: operator must be one of {sorted(OPERATORS)}")
    th = raw.get("threshold")
    if not isinstance(th, int | float) or isinstance(th, bool) or th < 0:
        raise AppetiteError(f"{w}: threshold must be a non-negative number")
    if raw["measure"] == "share" and th > 1:
        raise AppetiteError(f"{w}: a share threshold is a fraction from 0 to 1")
    if raw.get("mode", "alert") not in MODES:
        raise AppetiteError(f"{w}: mode must be one of {MODES}")
    for key in ("scope", "match"):
        if raw.get(key) is not None:
            if _has_count(raw[key]):
                raise AppetiteError(f"{w}.{key}: count conditions do not apply to model_facts")
            errs = dsl.validate(raw[key], f"{w}.{key}", field_ok=_field_ok)
            if errs:
                raise AppetiteError("; ".join(errs))
    if raw["measure"] == "share" and raw.get("scope") is None:
        raise AppetiteError(f"{w}: a share needs a scope (its denominator)")
    return Limit(lid, raw["title"].strip(), raw["statement_ref"].strip(), raw["measure"],
                 raw["operator"], float(th), raw.get("mode", "alert"), raw.get("scope"),
                 raw.get("match"))


def parse_appetite(doc: Any) -> Appetite:
    if not isinstance(doc, dict):
        raise AppetiteError("an appetite statement must be a mapping")
    for key in ("appetite", "version", "title", "limits"):
        if key not in doc:
            raise AppetiteError(f"appetite statement is missing {key!r}")
    limits = tuple(parse_limit(r) for r in doc["limits"] or [])
    ids = [x.id for x in limits]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise AppetiteError(f"duplicate limit ids: {dupes}")
    group = doc.get("committee_group")
    if group is not None and (not isinstance(group, str) or not group.strip()):
        raise AppetiteError("committee_group must be a group name or null")
    return Appetite(str(doc["appetite"]), str(doc["version"]), str(doc["title"]),
                    str(doc.get("statement") or ""), str(doc.get("approved_on") or ""), limits,
                    group)


def load_appetite(path: str | Path) -> Appetite:
    return parse_appetite(yaml.safe_load(Path(path).read_text()))


@functools.lru_cache(maxsize=1)
def default_appetites() -> tuple[Appetite, ...]:
    root = resources.files("osfi_mrm.appetite") / "statements"
    files = sorted((p for p in root.iterdir() if p.name.endswith((".yaml", ".yml"))),
                   key=lambda p: p.name)
    return tuple(parse_appetite(yaml.safe_load(p.read_text())) for p in files)


def _compare(op: str, actual: float, threshold: float) -> bool:
    return {"lte": actual <= threshold, "lt": actual < threshold, "gte": actual >= threshold,
            "gt": actual > threshold, "eq": actual == threshold}[op]


def measure(limit: Limit, facts: list[dict], now: _dt.datetime | None = None) -> dict:
    """Measure *limit* over *facts*: actual, in-scope and matching model keys, status, headroom."""
    now = now or _dt.datetime.now(_dt.UTC)
    in_scope = [f for f in facts if limit.scope is None or dsl.evaluate(limit.scope, f, now)]
    hits = [f for f in in_scope if limit.match is None or dsl.evaluate(limit.match, f, now)]
    if limit.measure == "share":
        actual = (len(hits) / len(in_scope)) if in_scope else None
    else:
        actual = float(len(hits))
    if actual is None:
        status, headroom = "no_data", None
    else:
        status = "within" if _compare(limit.operator, actual, limit.threshold) else "breach"
        headroom = (limit.threshold - actual) if limit.operator in ("lte", "lt") else (
            actual - limit.threshold)
    return {"limit_id": limit.id, "actual": actual, "numerator": len(hits),
            "denominator": len(in_scope), "status": status, "headroom": headroom,
            "scope_keys": [f["model_key"] for f in in_scope],
            "match_keys": [f["model_key"] for f in hits]}


def evaluate(appetites: tuple[Appetite, ...], facts: list[dict], previous: dict[str, dict],
             evaluated_at: str) -> tuple[list[dict], list[dict]]:
    """(status rows, scope rows) for every limit. *previous* maps limit_id -> its last status row,
    so a breach keeps the time it started (``breached_since``)."""
    status, scope = [], []
    for a in appetites:
        for lim in a.limits:
            m = measure(lim, facts)
            prev = previous.get(lim.id) or {}
            since = None
            if m["status"] == "breach":
                since = prev.get("breached_since") if prev.get("status") == "breach" else None
                since = since or evaluated_at
            status.append({
                "appetite": a.appetite, "appetite_version": a.version, "limit_id": lim.id,
                "title": lim.title, "statement_ref": lim.statement_ref, "measure": lim.measure,
                "operator": lim.operator, "threshold": lim.threshold, "mode": lim.mode,
                "actual": m["actual"], "numerator": m["numerator"],
                "denominator": m["denominator"], "headroom": m["headroom"],
                "status": m["status"], "breached_since": since, "evaluated_at": evaluated_at,
                "committee_group": a.committee_group,
            })
            matched = set(m["match_keys"])
            scope += [{"limit_id": lim.id, "model_key": k, "matches": k in matched}
                      for k in m["scope_keys"]]
    return status, scope

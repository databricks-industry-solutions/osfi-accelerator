"""Registry reads behind the REST API. Pure over an executor, so tests use a fake."""

from __future__ import annotations

import logging

from mrm_agent.submission import decode_documentation

from mrm_app import guidance, queries
from mrm_app.signoff import details_of, tier_policy_for
from mrm_app.sql import StatementError

logger = logging.getLogger("mrm_app")

SEVERITY_BY_RANK = {3: "high", 2: "warn", 1: "info"}
SIGNOFF_STATES = ("pending", "approved", "conditional", "rejected", "stale", "review_due",
                  "decommissioned")


class RegistryReader:
    def __init__(self, executor, catalog: str, schema: str, evidence_packs: str | None = None):
        self._x = executor
        # evidence_packs is the configured source (contract 0.3, 3.3), possibly outside the
        # registry schema.
        self._base = {"catalog": catalog, "schema": schema,
                      "evidence_packs": evidence_packs or f"{catalog}.{schema}.evidence_packs"}

    def _run(self, statement: str, **params) -> list[dict]:
        # Bind each base parameter only where the statement names it.
        base = {k: v for k, v in self._base.items() if f":{k}" in statement}
        return self._x.run(statement, {**base, **params})

    def _optional(self, statement: str, **params) -> tuple[list[dict], bool]:
        """Rows from a table that older installs may not have yet; (rows, available)."""
        try:
            return self._run(statement, **params), True
        except StatementError as e:
            if e.missing_object:
                return [], False
            raise

    # Public names for the request-scoped helpers (used by the pre-validation stream).
    def run(self, statement: str, **params) -> list[dict]:
        return self._run(statement, **params)

    def optional(self, statement: str, **params) -> tuple[list[dict], bool]:
        return self._optional(statement, **params)

    # --- overview --------------------------------------------------------------------------
    def overview(self) -> dict:
        models = self._run(queries.SCORECARD)
        status_rows, signoff_available = self._optional(queries.SIGNOFF_STATUS)
        status = {(r["model_key"], r.get("model_version")): r for r in status_rows}
        latest = {r["model_key"]: r for r in status_rows}
        for m in models:
            s = status.get((m["model_key"], m.get("model_version"))) or latest.get(m["model_key"])
            m["signoff_state"] = (s or {}).get("signoff_state") or (
                "pending" if signoff_available else None
            )
            m["signoff_decided_at"] = (s or {}).get("decided_at")
        kpis = {
            "models": len(models),
            "served": sum(1 for m in models if m.get("endpoint_name")),
            "high_gaps": sum(1 for m in models if m.get("max_severity") == "high"),
            "pending_signoff": sum(
                1 for m in models if m.get("signoff_state") in ("pending", "stale", "review_due")
            ) if signoff_available else None,
        }
        coverage, coverage_available = self._optional(queries.COVERAGE_GAPS)
        kpis["not_inventoried"] = len(coverage) if coverage_available else None
        kpis["decommissioned"] = sum(1 for m in models if m.get("status") == "decommissioned")
        retired, _ = self._optional(queries.RETIRED_MODELS)
        for r in retired:
            r["n_versions"] = _json_len(r.pop("versions", None))
            r["n_dependencies"] = _json_len(r.pop("lineage", None))
        kpis["retired"] = len(retired)
        return {"kpis": kpis, "models": models, "signoff_available": signoff_available,
                "retired": retired, "coverage": coverage}

    # --- one model -------------------------------------------------------------------------
    def model(self, model_key: str) -> dict | None:
        inv = self._run(queries.MODEL_INVENTORY, model_key=model_key)
        if not inv:
            return None
        signoffs, signoff_available = self._optional(queries.MODEL_SIGNOFFS, model_key=model_key)
        status, _ = self._optional(queries.MODEL_SIGNOFF_STATUS, model_key=model_key)
        runs, pv_available = self._optional(queries.MODEL_PREVALIDATION_RUNS, model_key=model_key)
        pv_findings, _ = (self._optional(queries.MODEL_PREVALIDATION_FINDINGS, model_key=model_key)
                          if pv_available else ([], False))
        docs, docs_available = self._optional(queries.MODEL_DOCUMENTATION, model_key=model_key)
        evaluations, evaluations_available = self._optional(queries.MODEL_EVALUATIONS,
                                                           model_key=model_key)
        policies, _ = self._optional(queries.TIER_POLICY)
        consumers, _ = self._optional(queries.MODEL_CONSUMERS, model_key=model_key)
        conditions, _ = self._optional(queries.MODEL_CONDITIONS, model_key=model_key)
        packs, _ = self._optional(queries.EVIDENCE_PACK, model_key=model_key,
                                  model_version=inv[0].get("model_version"))
        submission, _ = self._optional(queries.LATEST_SUBMISSION, model_key=model_key,
                                       model_version=inv[0].get("model_version"))
        return {
            "inventory": inv[0],
            "evaluations": {"available": evaluations_available, "runs": evaluations},
            "documentation": decode_documentation(docs[0]) if docs else None,
            "documentation_available": docs_available,
            "guidance": guidance.sections(),
            "lineage": self._run(queries.MODEL_LINEAGE, model_key=model_key),
            "monitoring": self._run(queries.MODEL_MONITORING, model_key=model_key),
            "findings": self._run(queries.MODEL_FINDINGS, model_key=model_key),
            "signoffs": signoffs,
            "signoff_status": status,
            "signoff_available": signoff_available,
            "prevalidation": {"available": pv_available, "runs": runs, "findings": pv_findings},
            "tier_policy": tier_policy_for(policies, details_of(inv[0]).get("risk_tier")),
            "consumers": consumers,
            "conditions": conditions,
            "evidence_pack": packs[0] if packs else None,
            "submission": submission[0] if submission else None,
        }

    # --- rules -----------------------------------------------------------------------------
    def rule_catalog(self) -> dict:
        rules, available = self._optional(queries.RULE_CATALOG)
        if not available:
            return {"available": False, "guidelines": []}
        failures = {r["rule_id"]: r for r in self._run(queries.RULE_FAILURES)}
        return {"available": True, "guidelines": group_rules(rules, failures)}

    def rule_candidates(self) -> dict:
        rows, available = self._optional(queries.RULE_CANDIDATES)
        return {"available": available, "candidates": rows}

    # --- guidelines ----------------------------------------------------------------------
    def guidelines(self) -> dict:
        rows, available = self._optional(queries.GUIDELINE_CATALOG)
        return {"available": available, "guidelines": rows}

    def locate(self, guideline: str, phrase: str) -> dict | None:
        rows, _ = self._optional(queries.GUIDELINE_LOCATE, guideline=guideline, phrase=phrase)
        return rows[0] if rows else None

    def guideline_element(self, guideline: str, element_id: int) -> dict | None:
        rows, _ = self._optional(queries.GUIDELINE_ELEMENT, guideline=guideline,
                                 element_id=element_id)
        return rows[0] if rows else None

    # --- risk appetite ---------------------------------------------------------------------
    def appetite(self) -> dict:
        limits, available = self._optional(queries.APPETITE_STATUS)
        history, _ = self._optional(queries.APPETITE_HISTORY) if available else ([], False)
        trend: dict[str, list] = {}
        for h in history:
            trend.setdefault(h["limit_id"], []).append(
                {"at": h.get("snapshot_at"), "actual": h.get("actual"), "status": h.get("status")})
        for lim in limits:
            lim["trend"] = trend.get(lim["limit_id"], [])
        reports, _ = self._optional(queries.BOARD_REPORTS)
        return {"available": available, "limits": limits, "board_reports": reports,
                "breached": sum(1 for x in limits if x.get("status") == "breach"),
                "blocking": sum(1 for x in limits if x.get("blocking"))}

    # --- sign-off --------------------------------------------------------------------------
    def signoff_queue(self, state: str | None = None) -> dict:
        rows, available = self._optional(queries.SIGNOFF_QUEUE)
        counts = {s: 0 for s in SIGNOFF_STATES}
        for r in rows:
            if r.get("signoff_state") in counts:
                counts[r["signoff_state"]] += 1
        if state:
            rows = [r for r in rows if r.get("signoff_state") == state]
        return {"available": available, "counts": counts, "items": rows}


def _json_len(value) -> int:
    if isinstance(value, str):
        import json

        try:
            value = json.loads(value)
        except ValueError:
            return 0
    return len(value) if isinstance(value, (list, dict)) else 0


def group_rules(rules: list[dict], failures: dict[str, dict]) -> list[dict]:
    """Group rule rows as guideline -> requirement -> rules, with failing-model counts."""
    guidelines: dict[str, dict] = {}
    for r in rules:
        g = guidelines.setdefault(
            r.get("guideline") or "unspecified",
            {"guideline": r.get("guideline") or "unspecified", "pack": r.get("pack"),
             "pack_version": r.get("pack_version"), "requirements": {}},
        )
        req_key = r.get("requirement") or "-"
        req = g["requirements"].setdefault(
            req_key,
            {"requirement": r.get("requirement"), "title": r.get("requirement_title"), "rules": []},
        )
        f = failures.get(r["rule_id"]) or {}
        req["rules"].append({
            **r,
            "models_failing": int(f.get("models_failing") or 0),
            "worst_severity": SEVERITY_BY_RANK.get(int(f.get("sev_rank") or 0)),
        })
    out = []
    for g in guidelines.values():
        reqs = sorted(g["requirements"].values(), key=lambda q: _req_sort(q["requirement"]))
        out.append({**g, "requirements": reqs})
    return out


def _req_sort(req: str | None):
    parts = []
    for p in (req or "").split("."):
        parts.append((0, int(p), "") if p.isdigit() else (1, 0, p))
    return parts

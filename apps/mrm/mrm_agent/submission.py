"""The model submission the pre-validation agent assesses.

Built from registry rows only, so the app and the job see the same thing:

* **evidence** — the inventory row, lineage edges, monitoring snapshots, open rule findings and
  sign-off decisions, and
* **documentation** — the ``model_documentation`` row the refresh job harvests: descriptions,
  tags, version history, run parameters and metrics, flavors and signature, data inputs and the
  training notebook (markdown, code and text outputs).

The deterministic rules see only the evidence. The agent also sees the documentation, which is
where purpose, methodology, assumptions, limitations and testing are written down.
"""

from __future__ import annotations

import json
from typing import Any

MAX_STR = 4000
MAX_LIST = 60
MAX_NOTEBOOK_CHARS = 30000
JSON_FIELDS = ("model_tags", "version_tags", "versions", "params", "metrics", "run_tags",
               "artifacts", "notebook", "data_dependencies", "errors")


def _plain(v: Any) -> Any:
    if hasattr(v, "toPython"):
        return v.toPython()
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def decode_documentation(row: dict | None) -> dict:
    """A ``model_documentation`` row with its JSON columns decoded."""
    out = {}
    for k, v in (row or {}).items():
        if k in JSON_FIELDS and isinstance(v, str):
            try:
                v = json.loads(v)
            except ValueError:
                pass
        out[k] = _plain(v)
    return out


def notebook_text(cells: list[dict]) -> list[str]:
    """The notebook as the agent reads it: every markdown cell, and code cells' text outputs."""
    out, used = [], 0
    for c in cells or []:
        if c.get("type") == "markdown":
            text = c.get("source") or ""
        elif c.get("output"):
            text = "[output] " + c["output"]
        else:
            continue
        if used + len(text) > MAX_NOTEBOOK_CHARS:
            out.append("…[further cells truncated]")
            break
        used += len(text)
        out.append(text)
    return out


def build_submission(evidence: dict, documentation: dict | None) -> dict:
    """Combine registry evidence and decoded documentation into one pruned, JSON-safe dict."""
    inv = {k: _plain(v) for k, v in (evidence.get("inventory") or {}).items()}
    if isinstance(inv.get("details"), str):
        try:
            inv["details"] = json.loads(inv["details"])
        except ValueError:
            pass

    def rows(key: str, keep: tuple[str, ...]) -> list[dict]:
        return [{k: _plain(r.get(k)) for k in keep} for r in evidence.get(key) or []]

    d = dict(documentation or {})
    docs = {k: d.get(k) for k in ("model_description", "version_description", "run_description",
                                  "model_tags", "version_tags", "params", "metrics", "run_tags",
                                  "data_dependencies", "notebook_path")}
    docs["versions"] = [{k: v.get(k) for k in ("version", "description", "aliases")}
                        for v in d.get("versions") or []]
    art = d.get("artifacts") or {}
    docs["flavors"] = sorted((art.get("flavors") or {}).keys())
    docs["signature"] = art.get("signature")
    docs["notebook"] = notebook_text(d.get("notebook") or [])
    sub = {
        "model": inv,
        "lineage": rows("edges", ("edge_type", "target", "provenance", "context")),
        "monitoring": rows("snapshots", ("source", "metric_name", "metric_value")),
        "open_rule_findings": rows("findings", ("rule_id", "requirement", "severity", "message")),
        "signoffs": rows("signoffs", ("model_version", "role", "decision", "decided_at")),
        "documentation": docs,
    }
    return prune(sub)


def prune(value: Any) -> Any:
    """Cap strings and lists so the submission fits a model context window."""
    if isinstance(value, str):
        return value if len(value) <= MAX_STR else value[:MAX_STR] + "…[truncated]"
    if isinstance(value, dict):
        return {k: prune(v) for k, v in value.items()}
    if isinstance(value, list):
        items = [prune(v) for v in value[:MAX_LIST]]
        return items + (["…[list truncated]"] if len(value) > MAX_LIST else [])
    return _plain(value)


def digest(submission: dict, limit: int = 1500) -> str:
    """A short text summary for the planner (purpose, type, use case, tags)."""
    m, d = submission.get("model") or {}, submission.get("documentation") or {}
    parts = [f"model_key: {m.get('model_key')}", f"model_type: {m.get('model_type')}",
             f"use_case: {m.get('use_case')}", f"served: {bool(m.get('endpoint_name'))}"]
    for key in ("model_description", "version_description", "run_description"):
        if d.get(key):
            parts.append(f"{key}: {d[key]}")
    tags = {**(d.get("model_tags") or {}), **(d.get("version_tags") or {})}
    if tags:
        parts.append("tags: " + json.dumps(tags, default=str))
    return "\n".join(parts)[:limit]

"""The model submission the pre-validation agent assesses.

A submission has two parts:

* **evidence** — what the registry already holds for the model (inventory row, lineage edges,
  monitoring snapshots, open rule findings, sign-off decisions), and
* **documentation** — what the developer wrote: the registered-model and version descriptions and
  tags, the training run's description, parameters, metrics and inputs, and the markdown of the
  notebook that trained it.

The deterministic rules see only the evidence. The agent also sees the documentation, which is
where conceptual soundness, assumptions, limitations and intended use are written down.
"""

from __future__ import annotations

import base64
import json
from typing import Any

MAX_STR = 4000
MAX_LIST = 60
MAX_NOTEBOOK_CHARS = 30000
_RUN_TAG_SKIP = ("mlflow.", "_")


def notebook_markdown(source: str) -> list[str]:
    """Markdown cells of a Databricks ``.py`` notebook source (``# MAGIC %md`` blocks)."""
    cells: list[str] = []
    current: list[str] | None = None
    for line in (source or "").splitlines():
        if line.startswith("# COMMAND ----------"):
            if current:
                cells.append("\n".join(current).strip())
            current = None
            continue
        if line.startswith("# MAGIC"):
            text = line[len("# MAGIC"):].removeprefix(" ")
            if current is None:
                if not text.startswith("%md"):
                    continue
                current = []
                text = text[3:].lstrip()
            current.append(text)
        elif current is not None and line.strip():
            if current:
                cells.append("\n".join(current).strip())
            current = None
    if current:
        cells.append("\n".join(current).strip())
    return [c for c in cells if c]


def _notebook_path(run_tags: dict) -> str | None:
    path = run_tags.get("mlflow.databricks.notebookPath")
    if path:
        return path
    if run_tags.get("mlflow.source.type") == "NOTEBOOK":
        return run_tags.get("mlflow.source.name")
    return None


def _export_notebook(w, path: str) -> list[str]:
    from databricks.sdk.service.workspace import ExportFormat

    resp = w.workspace.export(path, format=ExportFormat.SOURCE)
    source = base64.b64decode(resp.content or "").decode("utf-8", errors="replace")
    return notebook_markdown(source)


def collect_documentation(client, w, inventory: dict) -> dict:
    """Developer-written documentation for one model. Failures are recorded, not raised."""
    docs: dict[str, Any] = {}
    name, version = inventory.get("registered_model_name"), inventory.get("model_version")
    if name:
        try:
            rm = client.get_registered_model(name)
            docs["model_description"] = rm.description or None
            docs["model_tags"] = dict(getattr(rm, "tags", None) or {})
        except Exception as e:  # noqa: BLE001
            docs["model_error"] = f"{type(e).__name__}: {e}"
        if version:
            try:
                mv = client.get_model_version(name, str(version))
                docs["version_description"] = mv.description or None
                docs["version_tags"] = dict(getattr(mv, "tags", None) or {})
            except Exception as e:  # noqa: BLE001
                docs["version_error"] = f"{type(e).__name__}: {e}"
    run_id = inventory.get("run_id")
    if run_id:
        try:
            run = client.get_run(run_id)
            tags = dict(run.data.tags or {})
            docs["run_description"] = tags.get("mlflow.note.content")
            docs["run_params"] = dict(run.data.params or {})
            docs["run_metrics"] = dict(run.data.metrics or {})
            docs["run_tags"] = {k: v for k, v in tags.items() if not k.startswith(_RUN_TAG_SKIP)}
            inputs = getattr(run, "inputs", None)
            docs["run_inputs"] = [
                getattr(getattr(d, "dataset", None), "name", None)
                for d in (getattr(inputs, "dataset_inputs", None) or [])
            ]
            path = _notebook_path(tags)
            if path:
                docs["notebook_path"] = path
                try:
                    docs["notebook_markdown"] = _export_notebook(w, path)
                except Exception as e:  # noqa: BLE001
                    docs["notebook_error"] = f"{type(e).__name__}: {e}"
        except Exception as e:  # noqa: BLE001
            docs["run_error"] = f"{type(e).__name__}: {e}"
    return docs


def _plain(v: Any) -> Any:
    if hasattr(v, "toPython"):
        return v.toPython()
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def build_submission(evidence: dict, documentation: dict) -> dict:
    """Combine registry evidence and documentation into one pruned, JSON-safe submission."""
    inv = {k: _plain(v) for k, v in (evidence.get("inventory") or {}).items()}

    def rows(key: str, keep: tuple[str, ...]) -> list[dict]:
        return [{k: _plain(r.get(k)) for k in keep} for r in evidence.get(key) or []]

    sub = {
        "model": inv,
        "lineage": rows("edges", ("edge_type", "target", "provenance", "context")),
        "monitoring": rows("snapshots", ("source", "metric_name", "metric_value")),
        "open_rule_findings": rows("findings", ("rule_id", "requirement", "severity", "message")),
        "signoffs": rows("signoffs", ("model_version", "role", "decision", "decided_at")),
        "documentation": documentation,
    }
    return prune(sub)


def prune(value: Any, depth: int = 0) -> Any:
    """Cap strings, lists and the notebook so the submission fits a model context window."""
    if isinstance(value, str):
        return value if len(value) <= MAX_STR else value[:MAX_STR] + "…[truncated]"
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k == "notebook_markdown" and isinstance(v, list):
                out[k], used = [], 0
                for cell in v:
                    if used >= MAX_NOTEBOOK_CHARS:
                        out[k].append("…[further cells truncated]")
                        break
                    cell = prune(cell, depth + 1)
                    used += len(cell)
                    out[k].append(cell)
            else:
                out[k] = prune(v, depth + 1)
        return out
    if isinstance(value, list):
        items = [prune(v, depth + 1) for v in value[:MAX_LIST]]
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

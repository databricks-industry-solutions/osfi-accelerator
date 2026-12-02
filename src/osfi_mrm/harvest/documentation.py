"""Harvest a model's documentation into ``model_documentation`` (one row per model).

This is the evidence pack's narrative half: what the developer wrote and logged. The registry
already holds the structural evidence (inventory, lineage, monitoring); this adds

* the registered-model and version descriptions and tags, and the version history,
* the training run's description (``mlflow.note.content``), parameters, metrics and tags,
* the logged model's flavors and signature (from its ``MLmodel`` file) and top-level artifacts,
* the training notebook: markdown and code cells, with their text outputs when the run came from
  a job (the run export carries outputs; a workspace notebook export does not), and
* the run's dataset inputs.

Every part is best effort: a failure is recorded in ``errors`` and never fails the harvest. The app
renders the evidence pack from this row, and the pre-validation agent reads it as the submission's
documentation.
"""

from __future__ import annotations

import base64
import json
import re
import urllib.parse
from typing import Any

MAX_CELLS = 120
MAX_SOURCE = 6000
MAX_OUTPUT = 3000
_RUN_TAG_SKIP = ("mlflow.", "_")


# --------------------------------------------------------------------------- notebook parsing


def source_cells(source: str) -> list[dict]:
    """Cells of a Databricks ``.py`` notebook source: markdown (``# MAGIC %md``) and code."""
    cells: list[dict] = []
    for block in re.split(r"^# COMMAND -{5,}\s*$", source or "", flags=re.MULTILINE):
        lines = [ln for ln in block.splitlines() if ln.strip() != "# Databricks notebook source"]
        text = "\n".join(lines).strip()
        if not text:
            continue
        magic = [ln for ln in lines if ln.strip()]
        if magic and all(ln.startswith("# MAGIC") for ln in magic):
            body = "\n".join(ln[len("# MAGIC"):].removeprefix(" ") for ln in magic)
            if body.startswith("%md"):
                cells.append({"type": "markdown", "source": body[3:].lstrip()})
                continue
            cells.append({"type": "code", "source": body})
            continue
        cells.append({"type": "code", "source": text})
    return cells


def _output_text(results: Any) -> str | None:
    if not isinstance(results, dict):
        return None
    data, kind = results.get("data"), results.get("type")
    if kind == "table" and isinstance(data, list):
        cols = [c.get("name") for c in results.get("schema") or [] if isinstance(c, dict)]
        rows = ["\t".join(map(str, r)) for r in data[:10]]
        return "\n".join(["\t".join(map(str, cols))] + rows) if rows else None
    if isinstance(data, list):
        parts = [d.get("data") if isinstance(d, dict) else d for d in data]
        return "\n".join(str(p) for p in parts if isinstance(p, str)) or None
    return data if isinstance(data, str) and kind in (None, "text", "ansi", "raw") else None


def exported_cells(html: str) -> list[dict]:
    """Cells, with text outputs, from a job-run notebook export (the embedded notebook model)."""
    m = re.search(r"__DATABRICKS_NOTEBOOK_MODEL = '([^']+)'", html or "")
    if not m:
        return []
    model = json.loads(urllib.parse.unquote(base64.b64decode(m.group(1)).decode("utf-8")))
    cells = []
    for cmd in model.get("commands") or []:
        src = (cmd.get("command") or "").strip()
        if not src:
            continue
        if src.startswith("%md"):
            cells.append({"type": "markdown", "source": src[3:].lstrip()})
            continue
        cell = {"type": "code", "source": src}
        out = _output_text(cmd.get("results"))
        if out:
            cell["output"] = out[:MAX_OUTPUT]
        cells.append(cell)
    return cells


def _cap_cells(cells: list[dict]) -> list[dict]:
    out = []
    for c in cells[:MAX_CELLS]:
        c = dict(c)
        c["source"] = c["source"][:MAX_SOURCE]
        out.append(c)
    return out


def read_notebook(w, run_tags: dict) -> tuple[str | None, list[dict]]:
    """(notebook path, cells) for the run's source notebook; job runs include outputs."""
    path = run_tags.get("mlflow.databricks.notebookPath") or (
        run_tags.get("mlflow.source.name") if run_tags.get("mlflow.source.type") == "NOTEBOOK"
        else None)
    job_run = run_tags.get("mlflow.databricks.jobRunId")
    if job_run:
        from databricks.sdk.service.jobs import ViewsToExport

        export = w.jobs.export_run(int(job_run), views_to_export=ViewsToExport.CODE)
        for view in export.views or []:
            cells = exported_cells(view.content or "")
            if cells:
                return path, _cap_cells(cells)
    if path:
        from databricks.sdk.service.workspace import ExportFormat

        resp = w.workspace.export(path, format=ExportFormat.SOURCE)
        src = base64.b64decode(resp.content or "").decode("utf-8", errors="replace")
        return path, _cap_cells(source_cells(src))
    return None, []


# --------------------------------------------------------------------------- the row


def _signature(mlmodel: dict | None) -> dict | None:
    sig = (mlmodel or {}).get("signature")
    if not isinstance(sig, dict):
        return None
    out = {}
    for part in ("inputs", "outputs", "params"):
        raw = sig.get(part)
        try:
            out[part] = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            out[part] = raw
    return out


def _versions(client, name: str, aliases: dict[str, str]) -> list[dict]:
    by_version: dict[str, list[str]] = {}
    for alias, version in (aliases or {}).items():
        by_version.setdefault(str(version), []).append(alias)
    rows = []
    for mv in client.search_model_versions(f"name='{name}'"):
        rows.append({
            "version": str(mv.version), "created_at": mv.creation_timestamp,
            "created_by": getattr(mv, "user_id", None), "description": mv.description or None,
            "status": str(getattr(mv, "status", "") or "") or None, "run_id": mv.run_id,
            "aliases": sorted(by_version.get(str(mv.version), [])),
        })
    return sorted(rows, key=lambda r: int(r["version"]) if r["version"].isdigit() else 0,
                  reverse=True)


def collect(client, w, *, model_key: str, registry: dict | None, run: dict | None,
            mlmodel: dict | None, harvested_at: str) -> dict:
    """One ``model_documentation`` row. Parts that fail are listed in ``errors``."""
    errors: dict[str, str] = {}
    doc: dict[str, Any] = {"model_key": model_key, "harvested_at": harvested_at}
    reg = registry or {}
    name, version = reg.get("name"), reg.get("model_version")
    doc["model_version"] = str(version) if version is not None else None

    def attempt(key: str, fn):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 — documentation is best effort
            errors[key] = f"{type(e).__name__}: {e}"[:300]
            return None

    if name:
        rm = attempt("registered_model", lambda: client.get_registered_model(name))
        doc["model_description"] = getattr(rm, "description", None) or None
        aliases = dict(getattr(rm, "aliases", None) or {}) if rm else {}
        versions = attempt("versions", lambda: _versions(client, name, aliases)) or []
        doc["versions"] = versions
        current = next((v for v in versions if v["version"] == doc["model_version"]), {})
        doc["version_description"] = current.get("description")
    doc["model_tags"] = dict(reg.get("tags") or {})
    doc["version_tags"] = dict(reg.get("version_tags") or {})

    r = run or {}
    run_tags = dict(r.get("tags") or {})
    doc["run_description"] = run_tags.get("mlflow.note.content")
    doc["params"] = dict(r.get("params") or {})
    doc["metrics"] = dict(r.get("metrics") or {})
    doc["run_tags"] = {k: v for k, v in run_tags.items() if not k.startswith(_RUN_TAG_SKIP)}
    doc["data_dependencies"] = list(r.get("dataset_inputs") or [])

    flavors = {k: {kk: vv for kk, vv in (v or {}).items() if isinstance(vv, str | int | float)}
               for k, v in ((mlmodel or {}).get("flavors") or {}).items()}
    doc["artifacts"] = {"flavors": flavors, "signature": _signature(mlmodel)}
    if r.get("run_id"):
        listed = attempt("artifacts", lambda: client.list_artifacts(r["run_id"]))
        doc["artifacts"]["files"] = [
            {"path": a.path, "is_dir": a.is_dir, "size": a.file_size} for a in (listed or [])]

    path_cells = attempt("notebook", lambda: read_notebook(w, run_tags)) if run_tags else None
    doc["notebook_path"], doc["notebook"] = path_cells or (None, [])
    doc["errors"] = errors
    return doc


JSON_COLUMNS = ("model_tags", "version_tags", "versions", "params", "metrics", "run_tags",
                "artifacts", "notebook", "data_dependencies", "errors")
COLUMNS = ("model_key", "model_version", "model_description", "version_description",
           "run_description", *JSON_COLUMNS[:6], "notebook_path", *JSON_COLUMNS[6:],
           "harvested_at")


def to_row(doc: dict) -> dict:
    """The table row: JSON-encode the nested parts."""
    return {c: (json.dumps(doc.get(c), default=str) if c in JSON_COLUMNS else doc.get(c))
            for c in COLUMNS}

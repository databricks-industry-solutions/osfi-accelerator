"""Run the pre-validation for models in the registry and record the results."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from mrm_agent.engine import run_prevalidation
from mrm_agent.submission import build_submission, decode_documentation

from osfi_mrm.config import Settings


def result_rows(result: dict, *, run_id: str, model_key: str, model_version: str | None,
                guideline: str, endpoint: str, started_at: datetime,
                finished_at: datetime) -> tuple[dict, list[dict]]:
    """(``prevalidation_runs`` row, ``prevalidation_findings`` rows) for one engine result."""
    run = {
        "run_id": run_id, "model_key": model_key, "model_version": model_version,
        "guideline": guideline, "endpoint": endpoint, "status": result.get("status"),
        "error": result.get("error"), "domains": list(result.get("domains") or []),
        "verdict_counts": json.dumps(result.get("counts") or {}, sort_keys=True),
        "summary": json.dumps(result.get("summary") or {}),
        "notes": json.dumps(result.get("notes") or {}),
        "started_at": started_at, "finished_at": finished_at,
    }
    findings = [{
        "run_id": run_id, "model_key": model_key, "model_version": model_version,
        "guideline": guideline, "domain": f["domain"], "section_id": f["section_id"],
        "section_title": f["section_title"], "anchor": f["anchor"],
        "requirement": f["requirement"], "stage": f["stage"], "verdict": f["verdict"],
        "evidence": f["evidence"], "rationale": f["rationale"], "next_step": f["next_step"],
        "element_ids": list(f["element_ids"]), "cited": f["cited"], "assessed_at": finished_at,
    } for f in result.get("findings") or []]
    return run, findings


def select_models(inventory: list[dict], model_keys: list[str]) -> list[dict]:
    """The requested models, else every registered model in the registry."""
    if model_keys:
        wanted = set(model_keys)
        return [r for r in inventory if r["model_key"] in wanted]
    return [r for r in inventory if r.get("registered_model_name")]


def run_for_models(spark, settings: Settings, *, guideline: str, fn_schema: str,
                   model_keys: list[str], complete) -> list[dict]:
    """Pre-validate the selected models against *guideline*; returns the run rows written."""
    from osfi_mrm.gaps.run import _by_key, load_evidence
    from osfi_mrm.harvest.write import write_prevalidation

    toc = [r.asDict() for r in spark.sql(
        f"SELECT section_id, section_title FROM {fn_schema}.get_guideline_sections(:g)",
        args={"g": guideline}).collect()]
    cache: dict[int, list[dict]] = {}

    def read_section(section_id: int) -> list[dict]:
        if section_id not in cache:
            cache[section_id] = [r.asDict() for r in spark.sql(
                f"SELECT element_id, content FROM {fn_schema}.get_guideline_section(:g, :s)",
                args={"g": guideline, "s": int(section_id)}).collect()]
        return cache[section_id]

    inventory, edges, snaps, signoffs = load_evidence(spark, settings)
    findings = [r.asDict() for r in spark.table(settings.table("gap_findings")).collect()]
    docs = {r["model_key"]: r.asDict() for r in spark.table(
        settings.table("model_documentation")).collect()}
    by = {k: _by_key(v) for k, v in (("edges", edges), ("snapshots", snaps),
                                      ("findings", findings), ("signoffs", signoffs))}
    written = []
    for inv in select_models(inventory, model_keys):
        k = inv["model_key"]
        started = datetime.now(UTC)
        evidence = {"inventory": inv, **{name: rows.get(k, []) for name, rows in by.items()}}
        submission = build_submission(evidence, decode_documentation(docs.get(k)))
        result = run_prevalidation(complete, guideline=guideline, toc=toc,
                                   read_section=read_section, submission=submission)
        run, rows = result_rows(result, run_id=str(uuid.uuid4()), model_key=k,
                                model_version=inv.get("model_version"), guideline=guideline,
                                endpoint=settings.llm_endpoint, started_at=started,
                                finished_at=datetime.now(UTC))
        write_prevalidation(spark, settings.catalog, settings.registry_schema, run, rows)
        print(f"{k}: {run['status']} {run['verdict_counts']} ({len(rows)} requirement(s))")
        written.append(run)
    return written

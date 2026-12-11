"""Append-only performance evaluation evidence, shared by all governed model classes."""

from __future__ import annotations

import json
import math
import uuid
from datetime import UTC, datetime

from osfi_mrm.config import identifier
from osfi_mrm.model_classes import ModelIdentity, _text


def evaluation_record(
    *,
    identity: ModelIdentity,
    run_id: str,
    dataset_uri: str,
    metrics: dict,
    artifacts: list[str],
    outcome: str,
    evaluator: str,
    notes: str = "",
    dataset_digest: str = "",
    thresholds: dict | None = None,
    now: datetime | None = None,
) -> dict:
    """Validate and serialize evidence without converting a passing test into approval."""
    if outcome not in {"pass", "fail", "error"}:
        raise ValueError("outcome must be pass, fail or error")
    if not isinstance(metrics, dict) or (not metrics and outcome != "error"):
        raise ValueError("Completed evaluations require numeric metrics")
    clean = {}
    for key, value in metrics.items():
        _text(key, "metric name")
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError("Evaluation metrics must contain finite numeric values")
        clean[key] = float(value)
    if not isinstance(artifacts, list):
        raise TypeError("artifacts must list immutable result artifact references")
    artifact_refs = [_text(a, "artifact URI", 2000) for a in artifacts]
    if not artifact_refs and outcome != "error":
        raise ValueError("Completed evaluations require at least one result artifact")
    if thresholds is not None and not isinstance(thresholds, dict):
        raise ValueError("thresholds must be a mapping")
    when = now or datetime.now(UTC)
    if when.tzinfo is None:
        raise ValueError("recorded_at must contain a timezone")
    run_id = _text(run_id, "run_id")
    return {
        "evaluation_id": str(uuid.uuid4()),
        "model_key": identity.model_key,
        "model_version": identity.model_version,
        "model_class": identity.model_class,
        "serving_target": identity.serving_target,
        "model_owner": identity.owner,
        "run_id": run_id,
        "run_uri": f"runs:/{run_id}",
        "dataset_uri": _text(dataset_uri, "dataset_uri", 2000),
        "dataset_digest": str(dataset_digest),
        "metrics": json.dumps(clean, sort_keys=True),
        "artifacts": json.dumps(artifact_refs),
        "thresholds": json.dumps(thresholds or {}, allow_nan=False),
        "outcome": outcome,
        "evaluator": _text(evaluator, "evaluator"),
        "notes": str(notes),
        "recorded_at": when.isoformat(),
    }


def record_evaluation(spark, catalog: str, schema: str, **evidence) -> str:
    """Append one immutable assessment event; derive the recording actor in the database.

    Each call records a distinct event (even when rerunning the same MLflow run export).
    Refresh and retirement never delete these rows. Restrict MODIFY access to evaluators;
    the Delta appendOnly property rejects updates/deletes, including accidental rewrites.
    """
    row = evaluation_record(**evidence)
    registry = f"{identifier(catalog, 'catalog')}.{identifier(schema, 'schema')}"
    columns = list(row) + ["recorded_by"]
    expressions = [
        f"CAST(:{key} AS TIMESTAMP)" if key == "recorded_at" else f":{key}" for key in row
    ] + ["current_user()"]
    spark.sql(
        f"INSERT INTO {registry}.evaluation_runs ({', '.join(columns)}) "
        f"SELECT {', '.join(expressions)}",
        args=row,
    )
    return row["evaluation_id"]

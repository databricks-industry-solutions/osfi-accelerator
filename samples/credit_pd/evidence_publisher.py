"""Explicit demonstration publisher, separate from the read-only registry refresh.

Publishes an evaluation-only pack, not an institutional validation or approval.
Requires normal MODIFY permission on setup's default placeholder; grants no permissions.
"""

from __future__ import annotations

import hashlib
import json

from osfi_mrm.model_classes import ModelIdentity
from osfi_mrm.registry.ownership import require_managed_samples_schema
from osfi_mrm.registry.schema import EVIDENCE_PACKS_COMMENT

SAMPLE_CLASSES = {
    "pd_lifecycle": "mlflow_ml",
    "custom_llm": "custom_llm",
    "service_lifecycle": "model_service",
}
FORMAT = "osfi.demo.evaluation-pack/1"


def canonical_pack(identity: ModelIdentity, evaluations: list[dict]) -> tuple[str, str]:
    """Return exact UTF-8 JSON artifact contents and its SHA256 (no volatile build time)."""
    if not evaluations:
        raise ValueError("Evaluate the exact model revision before publishing evidence")
    for row in evaluations:
        if any(row.get(k) != getattr(identity, k) for k in (
            "model_key", "model_version", "model_class", "serving_target"
        )):
            raise ValueError("Evaluation evidence must match the exact model and target revision")
    pack = {
        "format": FORMAT,
        "demonstration_only": True,
        "limitations": "Synthetic evaluation evidence only; independent review still required.",
        "model_key": identity.model_key,
        "model_version": identity.model_version,
        "model_class": identity.model_class,
        "serving_target": identity.serving_target,
        "evaluations": sorted(evaluations, key=lambda r: r["evaluation_id"]),
    }
    contents = json.dumps(pack, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False)
    return contents, hashlib.sha256(contents.encode("utf-8")).hexdigest()


def publish_sample_evidence(spark, w, settings, workspace_dir: str,
                            identity: ModelIdentity, *, mlflow_client=None) -> dict:
    """Publish only allowlisted managed samples into an unchanged setup placeholder.

    An institution's external publisher or replacement view/table is never written.
    MLflow stores the canonical artifact before the source row is appended. Failed
    publication cannot create an approval; rebuilding different evidence stales one.
    """
    catalog, schema = require_managed_samples_schema(
        w, settings.catalog, settings.samples_schema, workspace_dir
    )
    allowed = {f"{catalog}.{schema}.{name}": kind for name, kind in SAMPLE_CLASSES.items()}
    if allowed.get(identity.model_key) != identity.model_class:
        raise ValueError("Publisher is restricted to managed lifecycle sample models")
    if not settings.evidence_packs_in_registry:
        raise ValueError("Demo publisher requires the default evidence_packs placeholder")
    table = w.tables.get(full_name=settings.evidence_packs)
    if table.comment != EVIDENCE_PACKS_COMMENT or getattr(table.table_type, "value",
                                                         table.table_type) != "MANAGED":
        raise ValueError("Demo publisher requires an unchanged managed setup placeholder")
    rows = spark.sql(
        f"SELECT * FROM {settings.registry}.evaluation_runs "
        "WHERE model_key = :model_key AND model_version = :model_version",
        args={"model_key": identity.model_key, "model_version": identity.model_version},
    ).collect()
    evaluations = []
    for row in rows:
        record = row.asDict(recursive=True)
        # Spark timestamps are serialized explicitly; other unsupported values fail closed.
        if hasattr(record.get("recorded_at"), "isoformat"):
            record["recorded_at"] = record["recorded_at"].isoformat()
        evaluations.append(record)
    contents, digest = canonical_pack(identity, evaluations)
    if mlflow_client is None:
        import mlflow as mlflow_client
    with mlflow_client.start_run(run_name="demo-evidence-publisher") as run:
        artifact = f"evidence/{digest}.json"
        mlflow_client.log_text(contents, artifact)
        uri = f"runs:/{run.info.run_id}/{artifact}"
    result = {"model_key": identity.model_key, "model_version": identity.model_version,
              "evidence_hash": digest, "evidence_format": FORMAT,
              "pack_json": contents, "evidence_pack_uri": uri}
    spark.sql(
        f"INSERT INTO {settings.evidence_packs} "
        "(model_key, model_version, evidence_hash, evidence_format, pack_json, "
        "evidence_pack_uri, built_at) SELECT :model_key, :model_version, :evidence_hash, "
        ":evidence_format, :pack_json, :evidence_pack_uri, current_timestamp()",
        args=result,
    )
    return result

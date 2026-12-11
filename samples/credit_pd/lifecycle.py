"""Exact-version deployment gate for the single-model walkthrough."""

from __future__ import annotations

import re

from osfi_mrm.config import identifier


def require_approval(
    spark, catalog: str, registry_schema: str, model_key: str, version: str
) -> None:
    """Fail closed before serving when UC has no current approval for this version.

    In Lakebase mode the operator must synchronize decisions before using this gate.
    Only identifiers enter the SQL text; the model and version stay bound parameters.
    """
    registry = f"{identifier(catalog, 'catalog')}.{identifier(registry_schema, 'registry_schema')}"
    if not isinstance(version, str) or not re.fullmatch(r"[1-9][0-9]*", version):
        raise ValueError("model_version must identify an explicit positive UC model version")
    rows = spark.sql(
        f"SELECT {registry}.is_approved(:model_key, :model_version) AS approved",
        args={"model_key": model_key, "model_version": version},
    ).collect()
    if len(rows) != 1 or rows[0]["approved"] is not True:
        raise RuntimeError(
            f"Deployment blocked: {model_key} version {version} needs a current independent "
            "review and approval. Refresh evidence and synchronize Lakebase decisions first."
        )


def lifecycle_endpoint(catalog: str, schema: str) -> str:
    """A separate endpoint keeps the walkthrough apart from the four-model showcase."""
    raw = f"mrm-lifecycle-{catalog}-{schema}".lower().replace("_", "-")
    return re.sub(r"[^a-z0-9-]", "-", raw)[:63].rstrip("-")

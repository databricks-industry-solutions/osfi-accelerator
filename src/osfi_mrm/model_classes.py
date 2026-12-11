"""One governance identity for artifacts and externally operated model services.

A model-service anchor is a metadata-only UC registered model, not a copy of provider
weights. Its explicit revision identifies the provider/configuration assessed by MRM.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from osfi_mrm.config import identifier

MODEL_CLASSES = ("mlflow_ml", "custom_llm", "model_service")


def _text(value: str, field: str, limit: int = 512) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{field} must be nonempty text of at most {limit} characters")
    if any(ord(c) < 32 for c in value):
        raise ValueError(f"{field} must not contain control characters")
    return value.strip()


@dataclass(frozen=True)
class ModelIdentity:
    model_key: str
    model_version: str
    model_class: str
    owner: str
    serving_target: str

    def __post_init__(self):
        for field in ("model_key", "model_version", "owner", "serving_target"):
            object.__setattr__(self, field, _text(getattr(self, field), field,
                                                 64 if field == "model_version" else 512))
        if self.model_class not in MODEL_CLASSES:
            raise ValueError(f"model_class must be one of {MODEL_CLASSES}")
        if self.model_version.lower() in {"latest", "champion", "candidate", "production"}:
            raise ValueError(
                "model_version must identify a fixed version or configuration revision"
            )
        if self.model_class == "model_service":
            parts = self.serving_target.split(".")
            if len(parts) != 3 or not all(
                re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", p) for p in parts
            ):
                raise ValueError("A model service target must be its three-part UC service name")
        elif not re.fullmatch(r"[1-9][0-9]*", self.model_version):
            raise ValueError("Artifact model_version must identify a numeric UC version")


def tag_registered_model(client, identity: ModelIdentity) -> None:
    """Tag the exact artifact version, or the metadata-only model-service anchor.

    Artifact revision tags stay on the version, so a candidate cannot change the identity
    of an existing champion. Model-service revisions live on the anchor (no UC versions).
    """
    values = {
        "mrm_model_class": identity.model_class,
        "mrm_serving_target": identity.serving_target,
    }
    if identity.model_class == "model_service":
        values["mrm_model_revision"] = identity.model_version
        for key, value in values.items():
            client.set_registered_model_tag(identity.model_key, key, value)
    else:
        for key, value in values.items():
            client.set_model_version_tag(identity.model_key, identity.model_version, key, value)


def register_service_model(
    name: str,
    service_name: str,
    revision: str,
    owner: str,
    description: str,
    *,
    client=None,
    w=None,
) -> ModelIdentity:
    """Create an in-scope governance anchor for an existing UC model service.

    This does not create the service, a provider account, a model artifact or an approval.
    Use a fresh revision/configuration digest whenever routing, prompt or provider changes.
    """
    parts = name.split(".")
    if len(parts) != 3:
        raise ValueError("name must be catalog.schema.model")
    for part in parts:
        identifier(part, "anchor name")
    identity = ModelIdentity(name, revision, "model_service", owner, service_name)
    description = _text(description, "description", 10000)
    if client is None:
        from mlflow import MlflowClient

        client = MlflowClient(registry_uri="databricks-uc")
    if w is None:
        from databricks.sdk import WorkspaceClient

        w = WorkspaceClient()
    from mlflow.exceptions import MlflowException

    try:
        client.create_registered_model(
            name,
            description=description,
            tags={
                "mrm_model_class": "model_service",
                "mrm_serving_target": service_name,
                "mrm_model_revision": revision,
                "mrm_model_type": "llm",
            },
        )
    except MlflowException as error:
        if error.error_code != "RESOURCE_ALREADY_EXISTS":
            raise
        existing = client.get_registered_model(name)
        existing_tags = existing.tags or {}
        if (
            existing_tags.get("mrm_model_class") != "model_service"
            or existing_tags.get("mrm_serving_target") != service_name
        ):
            raise ValueError("Existing model is not an anchor for this service") from error
        tag_registered_model(client, identity)
        client.update_registered_model(name, description=description)
    w.registered_models.update(full_name=name, owner=owner)
    return identity


def require_approval(spark, catalog: str, schema: str, identity: ModelIdentity) -> None:
    """Check exact-version approval for every class before deployment or business use.

    Model-service evaluation calls are development testing; business access still needs
    deployment permissions. Synchronize Lakebase decisions before using this UC gate.
    """
    registry = f"{identifier(catalog, 'catalog')}.{identifier(schema, 'schema')}"
    rows = spark.sql(
        f"SELECT {registry}.is_approved(:model_key, :model_version) AS approved",
        args={"model_key": identity.model_key, "model_version": identity.model_version},
    ).collect()
    if len(rows) != 1 or rows[0]["approved"] is not True:
        raise RuntimeError("Current approval for this exact model revision is required")

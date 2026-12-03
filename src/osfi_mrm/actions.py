"""One-call governance actions, using native Unity Catalog objects and tags only.

Each function is a thin wrapper over the MLflow (UC registry) client, so the same thing can be
done from Catalog Explorer, the MLflow API, Terraform or a deployment job; nothing here is
required. The registry picks the result up on its next refresh.

* :func:`register_external_model`: put a model that lives outside Databricks (vendor, spreadsheet,
  another platform) in the inventory (E-23 2.1) as a metadata-only UC registered model.
* :func:`decommission_model`: formally retire a model (E-23 3.6). It stays in the inventory as
  ``decommissioned`` until it is deleted, so the record is kept as E-23 2.1 expects.

Approving and signing off is one click on the app's Model page, or one call to
``POST /api/signoff/decisions``; the native read is the ``is_approved(model, version)`` UC function.
"""

from __future__ import annotations

import datetime as dt
import re

ORIGINS = ("vendor", "internal", "open_source", "third_party_data")
_NAME = re.compile(r"^[A-Za-z0-9_]+\.[A-Za-z0-9_]+\.[A-Za-z0-9_]+$")


def _client(client):
    if client is not None:
        return client
    from mlflow import MlflowClient

    return MlflowClient(registry_uri="databricks-uc")


def _check_name(name: str) -> None:
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError(f"name must be catalog.schema.model: {name!r}")


def _check_date(value: str | None, key: str) -> None:
    if value is not None:
        try:
            dt.date.fromisoformat(value)
        except ValueError as e:
            raise ValueError(f"{key} must be YYYY-MM-DD") from e


def register_external_model(name: str, description: str, *, origin: str = "vendor",
                            developer: str | None = None, risk_tier: str | None = None,
                            use_case: str | None = None, model_type: str | None = None,
                            deployed_on: str | None = None, owner: str | None = None,
                            tags: dict | None = None, client=None, w=None) -> str:
    """Register a model that is not built on Databricks, so it is inventoried and governed.

    Creates a UC registered model with no versions (metadata only) in a schema the refresh
    scopes, tagged with the E-23 Appendix 1 fields that the registry harvests. Returns *name*.
    """
    _check_name(name)
    if not description or not description.strip():
        raise ValueError("description is required (E-23 Appendix 1: description of key features and use)")
    if origin not in ORIGINS:
        raise ValueError(f"origin must be one of {ORIGINS}")
    _check_date(deployed_on, "deployed_on")
    governed = {"mrm_model_origin": origin, "mrm_developer": developer, "mrm_risk_tier": risk_tier,
                "mrm_use_case": use_case, "mrm_model_type": model_type,
                "mrm_deployed_on": deployed_on}
    all_tags = {k: v for k, v in governed.items() if v} | {
        k: str(v) for k, v in (tags or {}).items() if v is not None}
    _client(client).create_registered_model(name, tags=all_tags, description=description.strip())
    if owner:
        if w is None:
            from databricks.sdk import WorkspaceClient

            w = WorkspaceClient()
        w.registered_models.update(full_name=name, owner=owner)
    return name


def decommission_model(name: str, reason: str, *, retain_until: str | None = None,
                       client=None) -> dict:
    """Formally retire a model: tag it ``mrm_status=decommissioned`` with the reason and a
    retention date. The model and its versions stay in Unity Catalog (benchmark / fallback, E-23
    3.6) and in the inventory; a rule flags it if it is still served. Returns the tags set."""
    _check_name(name)
    if not reason or not reason.strip():
        raise ValueError("reason is required (E-23 3.6 lists performance, business or regulatory change, obsolescence)")
    _check_date(retain_until, "retain_until")
    c = _client(client)
    tags = {"mrm_status": "decommissioned", "mrm_decommission_reason": reason.strip()[:500],
            "mrm_decommissioned_on": dt.datetime.now(dt.UTC).date().isoformat()}
    if retain_until:
        tags["mrm_retain_until"] = retain_until
    for k, v in tags.items():
        c.set_registered_model_tag(name, k, v)
    return tags


def reactivate_model(name: str, *, client=None) -> None:
    """Undo :func:`decommission_model` (for example, a mistaken retirement)."""
    _check_name(name)
    _client(client).set_registered_model_tag(name, "mrm_status", "active")

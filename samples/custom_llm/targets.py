"""Validate the concrete target associated with evaluation or approved use."""

from __future__ import annotations

import hashlib
import json


def configuration_revision(config: dict, service: str) -> str:
    if config.get("name", "").removeprefix("model-services/") != service:
        raise ValueError("The configuration snapshot must identify the selected model service")
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()


def require_served_version(w, endpoint: str, model_name: str, version: str) -> None:
    """Reject monitoring attribution when the endpoint serves another artifact/revision."""
    state = w.serving_endpoints.get(endpoint)
    ready = getattr(getattr(state, "state", None), "ready", None)
    updating = getattr(getattr(state, "state", None), "config_update", None)
    if (
        getattr(ready, "value", ready) != "READY"
        or getattr(updating, "value", updating) != "NOT_UPDATING"
    ):
        raise RuntimeError("The endpoint must finish its current configuration update")
    entities = getattr(getattr(state, "config", None), "served_entities", None) or []
    if not entities or any(
        e.entity_name != model_name or str(e.entity_version) != version for e in entities
    ):
        raise RuntimeError(
            "The live endpoint does not exclusively serve the selected model version"
        )

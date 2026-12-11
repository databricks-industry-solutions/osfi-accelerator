"""Validate the concrete target associated with evaluation or approved use."""

from __future__ import annotations

import hashlib
import json
import re


def configuration_revision(config: dict, service: str) -> str:
    if config.get("name", "").removeprefix("model-services/") != service:
        raise ValueError("The configuration snapshot must identify the selected model service")
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()


def require_served_version(w, endpoint: str, model_name: str, version: str) -> None:
    """Reject monitoring attribution when the endpoint serves another artifact/revision."""
    if not isinstance(version, str) or not re.fullmatch(r"[1-9][0-9]*", version):
        raise ValueError("Monitoring requires an explicit positive UC model version")
    state = w.serving_endpoints.get(endpoint)
    ready = getattr(getattr(state, "state", None), "ready", None)
    updating = getattr(getattr(state, "state", None), "config_update", None)
    if (
        getattr(ready, "value", ready) != "READY"
        or getattr(updating, "value", updating) != "NOT_UPDATING"
        or getattr(state, "pending_config", None) is not None
    ):
        raise RuntimeError("The endpoint must finish its current configuration update")
    entities = getattr(getattr(state, "config", None), "served_entities", None) or []
    if not entities or any(
        getattr(e, "entity_name", None) != model_name
        or str(getattr(e, "entity_version", None)) != version for e in entities
    ):
        raise RuntimeError(
            "The live endpoint does not exclusively serve the selected model version"
        )

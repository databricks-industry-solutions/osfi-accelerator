"""Serve the champion PD model on its own endpoint with an AI Gateway inference table."""

from __future__ import annotations

import re
from datetime import timedelta

from databricks.sdk.errors import NotFound
from databricks.sdk.service.serving import (
    AiGatewayInferenceTableConfig,
    EndpointCoreConfigInput,
    EndpointStateConfigUpdate,
    ServedEntityInput,
)


def endpoint_name(catalog: str, schema: str) -> str:
    raw = f"mrm-pd-{catalog}-{schema}".lower().replace("_", "-")
    return re.sub(r"[^a-z0-9-]", "-", raw)[:63].rstrip("-")


def ensure_endpoint(w, name: str, model_name: str, version: str, catalog: str, schema: str,
                    inference_prefix: str = "pd_inference") -> None:
    entity = ServedEntityInput(entity_name=model_name, entity_version=str(version),
                               workload_size="Small", scale_to_zero_enabled=True)
    try:
        existing = w.serving_endpoints.get(name)
        # Updating while a previous config update is still rolling out is rejected with
        # ResourceConflict ("served entities are currently being updated"); wait it out first.
        state = getattr(existing, "state", None)
        if getattr(state, "config_update", None) == EndpointStateConfigUpdate.IN_PROGRESS:
            w.serving_endpoints.wait_get_serving_endpoint_not_updating(
                name, timeout=timedelta(minutes=40))
        w.serving_endpoints.update_config_and_wait(name=name, served_entities=[entity])
    except NotFound:
        w.serving_endpoints.create_and_wait(
            name=name, config=EndpointCoreConfigInput(name=name, served_entities=[entity]))
    w.serving_endpoints.put_ai_gateway(
        name=name,
        inference_table_config=AiGatewayInferenceTableConfig(
            catalog_name=catalog, schema_name=schema, table_name_prefix=inference_prefix,
            enabled=True),
    )


def smoke_score(w, name: str, records: list[dict]):
    return w.serving_endpoints.query(name=name, dataframe_records=records)

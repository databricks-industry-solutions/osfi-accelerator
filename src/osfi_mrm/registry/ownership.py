"""Ownership markers: which schemas (and Genie space) the accelerator created."""

from __future__ import annotations

import re

from databricks.sdk.errors import NotFound

from osfi_mrm.config import identifier

MANAGED_PROPERTY = "osfi_mrm.managed"
MANAGED_VALUE = "true"
GENIE_SPACE_PROPERTY = "osfi_mrm.genie_space_id"
GENIE_SPACE_ID = re.compile(r"[0-9a-f]{32}")


def schema_properties(w, full_name: str) -> dict | None:
    """Schema DBPROPERTIES, or ``None`` when the schema does not exist."""
    try:
        return dict(w.schemas.get(full_name).properties or {})
    except NotFound:
        return None


def is_managed(w, full_name: str) -> bool:
    """True only for schemas created by setup (carrying the ownership marker)."""
    props = schema_properties(w, full_name)
    return props is not None and props.get(MANAGED_PROPERTY) == MANAGED_VALUE


def recorded_genie_space_id(w, registry: str) -> str | None:
    """The Genie space id setup recorded on a managed registry schema, if any.

    The id is used in a REST path (and a DELETE at teardown), so anything that is not a
    32-character lowercase hex id is ignored with a warning.
    """
    return genie_space_id_from(schema_properties(w, registry), registry)


def genie_space_id_from(props: dict | None, registry: str) -> str | None:
    """``recorded_genie_space_id`` over already-read schema properties (no extra read)."""
    props = props or {}
    if props.get(MANAGED_PROPERTY) != MANAGED_VALUE:
        return None
    space_id = props.get(GENIE_SPACE_PROPERTY) or None
    if space_id is not None and not GENIE_SPACE_ID.fullmatch(space_id):
        print(f"WARNING: ignoring malformed Genie space id recorded on {registry}: {space_id!r}")
        return None
    return space_id


def require_managed_samples_schema(
    w, catalog: str, samples_schema: str, workspace_dir: str
) -> tuple[str, str]:
    """Guard for the sample notebooks: validated (catalog, schema) of a setup-created schema.

    The samples write tables, models, endpoints and monitors into the schema, so it must be
    one the accelerator owns (teardown later drops it); otherwise run ``mrm_setup`` first.
    """
    catalog = identifier(catalog, "catalog")
    samples_schema = identifier(samples_schema, "samples_schema")
    if not workspace_dir:
        raise ValueError("workspace_dir is a required job parameter")
    full_name = f"{catalog}.{samples_schema}"
    if not is_managed(w, full_name):
        raise RuntimeError(
            f"{full_name} is not an accelerator-managed schema (missing, or no "
            f"'{MANAGED_PROPERTY}' marker); run the mrm_setup job first"
        )
    return catalog, samples_schema

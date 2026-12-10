"""Remove what the accelerator created at runtime (bundle destroy removes the rest)."""

from __future__ import annotations

from databricks.sdk.errors import NotFound

from osfi_mrm.config import Settings
from osfi_mrm.harvest.readers import served_entity_names
from osfi_mrm.registry.ownership import (
    MANAGED_PROPERTY,
    MANAGED_VALUE,
    genie_space_id_from,
    schema_properties,
)


def endpoints_serving(w, prefixes: set[str]) -> list[str]:
    """Endpoints serving (or rolling out) an entity inside any of the *prefixes* schemas.

    Matches the union of the live ``config`` and the ``pending_config`` served entities, so
    an endpoint still on its first rollout (``config`` is ``None`` in the list summary) is
    found too.
    """
    wanted = tuple(f"{p}." for p in prefixes)
    names = set()
    for ep in w.serving_endpoints.list():
        if any(n.startswith(wanted) for n in served_entity_names(w, ep)):
            names.add(ep.name)
    return sorted(names)


def _owned_workspace_dirs(workspace_dir: str, managed: list[str]) -> list[str]:
    """The experiments/monitoring folders to delete, only inside an accelerator bundle folder.

    A wrong ``workspace_dir`` (empty, or a shared folder) must never trigger a recursive
    delete, so it has to sit under a bundle root (``/.bundle/``) and at least one schema
    must carry the ownership marker.
    """
    if not workspace_dir:
        return []
    if not managed:
        print(f"WARNING: not deleting workspace folders under '{workspace_dir}': "
              "no accelerator-managed schema found")
        return []
    if "/.bundle/" not in workspace_dir:
        print(f"WARNING: not deleting workspace folders under '{workspace_dir}': "
              "not a bundle folder (no '/.bundle/')")
        return []
    return [f"{workspace_dir}/{sub}" for sub in ("experiments", "monitoring")]


def run_teardown(w, spark, settings: Settings, workspace_dir: str, drop_schemas: bool) -> dict:
    managed, props = [], {}
    for fq in (settings.samples, settings.registry):
        props[fq] = schema_properties(w, fq)  # one read per schema for the whole teardown
        if (props[fq] or {}).get(MANAGED_PROPERTY) == MANAGED_VALUE:
            managed.append(fq)
        else:
            print(f"WARNING: skipping {fq}: not an accelerator-managed schema "
                  f"(missing or no '{MANAGED_PROPERTY}' marker)")

    genie_space = None
    if settings.registry in managed:
        space_id = genie_space_id_from(props[settings.registry], settings.registry)
        if space_id:
            try:
                w.api_client.do("DELETE", f"/api/2.0/genie/spaces/{space_id}")
                genie_space = space_id
            except NotFound:
                pass

    endpoints = endpoints_serving(w, set(managed))
    failures = []
    for name in endpoints:
        try:
            w.serving_endpoints.delete(name)
        except NotFound:
            pass
        except Exception as e:  # noqa: BLE001 # collected; raised before anything is dropped
            failures.append(f"{name}: {e}")
    if failures:
        raise RuntimeError(
            "could not delete serving endpoints; schemas were NOT dropped. Fix the errors "
            "and re-run teardown: " + "; ".join(failures)
        )

    monitors = 0
    for fq in managed:
        catalog, schema = fq.split(".")
        try:
            tables = list(w.tables.list(catalog_name=catalog, schema_name=schema))
        except NotFound:
            continue
        for table in tables:
            try:
                w.data_quality.delete_monitor(object_type="table", object_id=table.table_id)
                monitors += 1
            except NotFound:
                pass

    # The evidence_packs source belongs to the system that builds packs (sign-off data contract
    # 0.3, 3.3). The placeholder inside the registry schema goes with it; a configured source
    # anywhere else is never dropped, even if it was put in one of the accelerator's schemas.
    external = None if settings.evidence_packs_in_registry else settings.evidence_packs
    keep = {external.rsplit(".", 1)[0]} if external else set()
    for fq in sorted(keep & set(managed)):
        print(f"WARNING: not dropping {fq}: it holds the configured evidence_packs source "
              f"{external}, which the accelerator does not own")

    dropped = []
    if drop_schemas:
        for path in _owned_workspace_dirs(workspace_dir, managed):
            try:
                w.workspace.delete(path, recursive=True)
            except NotFound:
                pass
        for fq in managed:
            if fq in keep:
                continue
            spark.sql(f"DROP SCHEMA IF EXISTS {fq} CASCADE")
            dropped.append(fq)
    return {"endpoints": endpoints, "monitors": monitors, "schemas_dropped": dropped,
            "genie_space": genie_space}

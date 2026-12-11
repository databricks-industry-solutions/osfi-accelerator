"""Thin platform readers: MLflow/UC registry, runs, model resources, serving, monitors.

Each function fetches raw platform objects via ``MlflowClient`` or the
Databricks SDK and returns a plain ``dict`` (or ``list[dict]``, ``list[str]``,
``str | None``, ``dict | None``).

Contract
--------
- No I/O beyond the mlflow / SDK calls specified here.
- Missing or None attributes surface as ``None`` or ``[]`` through ``getattr`` /
  None-guards. The only exceptions caught are ``NotFound`` for an object that can
  disappear between two calls (an endpoint, a monitor) and ``ValueError`` for an
  undecodable dataset source; everything else propagates to the per-model guard in
  ``osfi_mrm.harvest.harvest``.
- Dict field names are a **CONTRACT** consumed by ``osfi_mrm.harvest.assemble``;
  do **not** rename them.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import tempfile

import mlflow
import yaml
from databricks.sdk.errors import NotFound
from databricks.sdk.service.serving import EndpointStateConfigUpdate

from osfi_mrm import tags

# ---------------------------------------------------------------------------
# A — Registry reader (MlflowClient, Unity Catalog)
# ---------------------------------------------------------------------------


def read_registry(client, model_name: str, w=None) -> dict:
    """Return a summary dict for a UC registered model.

    Calls ``get_registered_model`` (not ``search_registered_models``) to
    obtain real dict/attr data.  Objects returned by the search API expose
    ``.tags`` and ``.aliases`` as bound methods, not data.

    ``MlflowClient.get_registered_model`` does not expose the model owner;
    the UC Models SDK (``w.registered_models``) does.  Pass the
    ``WorkspaceClient`` as ``w`` to populate the ``owner`` field.

    Parameters
    ----------
    client : mlflow.tracking.MlflowClient
    model_name : str
        Fully-qualified UC name (``catalog.schema.model``).
    w : databricks.sdk.WorkspaceClient | None
        Optional; used to fetch the owner via the UC Models SDK.

    Returns
    -------
    dict
        Keys: ``name``, ``champion_version``, ``tags``, ``version_tags``,
        ``model_version``, ``run_id``, ``model_id``, ``source``, ``owner``, ``developer``
        (the selected candidate/champion version's creator).
    """
    rm = client.get_registered_model(model_name)
    aliases: dict = rm.aliases if rm.aliases else {}
    champion_version: str | None = aliases.get("champion")
    from osfi_mrm.discovery.registered import selected_version

    model_tags = dict(rm.tags or {})
    service = tags.get(model_tags, "model_class") == "model_service"
    model_version, _ = (None, None) if service else selected_version(client, model_name, aliases)

    run_id = None
    model_id = None
    source = None
    developer = None
    deployment_state = None
    version_tags: dict = {}

    if model_version is not None:
        mv = client.get_model_version(model_name, model_version)
        run_id = mv.run_id
        model_id = getattr(mv, "model_id", None)
        source = mv.source
        # E-23 Appendix 1 "model developer": the identity that created the version.
        developer = getattr(mv, "user_id", None) or None
        version_tags = dict(mv.tags) if mv.tags else {}
        # MLflow 3 deployment job (native change control, E-23 3.5): this version's run state.
        st = getattr(mv, "deployment_job_state", None)
        if st is not None and (getattr(st, "job_id", None) or getattr(st, "run_state", None)):
            deployment_state = {"job_id": getattr(st, "job_id", None),
                                "run_id": getattr(st, "run_id", None),
                                "run_state": str(getattr(st, "run_state", None) or ""),
                                "task": getattr(st, "current_task_name", None)}

    # Owner: available from the UC Models SDK (not from MlflowClient).
    owner: str | None = None
    if w is not None:
        # non-critical; leave owner as None on any failure
        with contextlib.suppress(Exception):
            sdk_model = w.registered_models.get(full_name=model_name)
            owner = getattr(sdk_model, "owner", None)

    return {
        "name": model_name,
        "champion_version": champion_version,
        "tags": dict(rm.tags) if rm.tags else {},
        "version_tags": version_tags,
        "model_version": (tags.get(model_tags, "model_revision") if service else
                          str(model_version) if model_version is not None else None),
        "run_id": run_id,
        "model_id": model_id,
        "source": source,
        "owner": owner,
        "developer": developer,
        "deployment_job_id": getattr(rm, "deployment_job_id", None) or None,
        "deployment_state": deployment_state,
    }


# ---------------------------------------------------------------------------
# C — Run / dataset-inputs reader (MlflowClient)
# ---------------------------------------------------------------------------


def read_run(client, run_id: str) -> dict:
    """Return a flat run dict from MLflow.

    The ``dataset_inputs`` list is assembled from
    ``run.inputs.dataset_inputs``; ``delta_table_name`` is extracted by
    JSON-decoding each dataset's ``source`` string; ``context`` is the value
    of the ``mlflow.data.context`` InputTag, if present.

    Parameters
    ----------
    client : mlflow.tracking.MlflowClient
    run_id : str

    Returns
    -------
    dict
        Keys: ``run_id``, ``experiment_id``, ``user_id``, ``params``, ``metrics``,
        ``tags``, ``dataset_inputs``.
    """
    run = client.get_run(run_id)
    data = run.data

    dataset_inputs = []
    for di in (run.inputs.dataset_inputs or []):
        ds = di.dataset
        try:
            source_obj = json.loads(ds.source or "{}")
        except ValueError:
            continue  # undecodable source: skip this input, keep the rest of the run
        if not isinstance(source_obj, dict):
            continue
        delta_table_name = source_obj.get("delta_table_name")

        context = None
        for tag in (di.tags or []):
            if tag.key == "mlflow.data.context":
                context = tag.value
                break

        dataset_inputs.append(
            {
                "name": ds.name,
                "delta_table_name": delta_table_name,
                "source_type": ds.source_type,
                "context": context,
            }
        )

    return {
        "run_id": run_id,
        "experiment_id": run.info.experiment_id,
        "user_id": getattr(run.info, "user_id", None) or None,
        "params": dict(data.params),
        "metrics": dict(data.metrics),
        "tags": dict(data.tags),
        "dataset_inputs": dataset_inputs,
    }


# ---------------------------------------------------------------------------
# B — Model artifact / resources reader
# ---------------------------------------------------------------------------


def read_resources(client, model_id: str) -> dict | None:
    """The ``resources`` block of the logged model's MLmodel (see :func:`read_mlmodel`)."""
    return (read_mlmodel(client, model_id) or {}).get("resources") or None


def read_mlmodel(client, model_id: str) -> dict | None:
    """Download the MLmodel artifact and return it parsed (flavors, signature, resources).

    The ``models:/{model_id}`` URI is the only working form for UC models
    when only ``mlflow-skinny`` is installed.  The alias-based URI and
    ``mlflow.models.get_model_info`` both require the full ``mlflow[databricks]``
    extra, which is not present.

    Parameters
    ----------
    client : mlflow.tracking.MlflowClient
        Kept for interface symmetry; the artifact download uses
        ``mlflow.artifacts.download_artifacts`` directly.
    model_id : str
        The ``model_id`` field from ``get_model_version`` (``"m-<uuid>"``).

    Returns
    -------
    dict | None
        The parsed ``MLmodel`` file.
    """
    # TemporaryDirectory cleans up the downloaded artifact once the MLmodel file
    # has been read, so repeated refreshes do not accumulate temp dirs on the driver.
    with tempfile.TemporaryDirectory() as tmp:
        path = mlflow.artifacts.download_artifacts(
            artifact_uri=f"models:/{model_id}",
            dst_path=tmp,
        )
        mlmodel_path = os.path.join(path, "MLmodel")
        with open(mlmodel_path) as fh:
            return yaml.safe_load(fh) or None


# ---------------------------------------------------------------------------
# E — Serving endpoint readers (databricks-sdk)
# ---------------------------------------------------------------------------


def _served_entities(ep) -> list:
    """Served entities of the live ``config`` followed by the ``pending_config`` ones."""
    out: list = []
    for cfg in (getattr(ep, "config", None), getattr(ep, "pending_config", None)):
        out.extend(getattr(cfg, "served_entities", None) or [])
    return out


def _detailed(w, ep):
    """Re-read a listed endpoint when its summary cannot be trusted.

    ``serving_endpoints.list()`` returns ``ServingEndpoint`` summaries, which carry only the
    live ``config`` (``None`` during the first rollout) and no ``pending_config``. An endpoint
    with no listed entities, or with a config update in progress, is fetched with ``get()``.
    Returns ``None`` when the endpoint was deleted in between.
    """
    update = getattr(getattr(ep, "state", None), "config_update", None)
    if _served_entities(ep) and update != EndpointStateConfigUpdate.IN_PROGRESS:
        return ep
    try:
        return w.serving_endpoints.get(ep.name)
    except NotFound:
        return None


def served_entity_names(w, ep) -> list[str]:
    """Entity names an endpoint serves or is rolling out (live then pending, de-duplicated)."""
    detail = _detailed(w, ep)
    names: list[str] = []
    for se in _served_entities(detail) if detail is not None else []:
        name = getattr(se, "entity_name", None)
        if name and name not in names:
            names.append(name)
    return names


def read_serving(w, endpoint_name: str | None) -> dict | None:
    """Return a serving endpoint summary dict, or ``None`` when no endpoint is given.

    The served entity comes from the live ``config``; an endpoint on its first rollout
    (no live config yet) reports the entity from its ``pending_config``.

    Parameters
    ----------
    w : databricks.sdk.WorkspaceClient
    endpoint_name : str | None
        Pass ``None`` (e.g. no entry in ``endpoint_index``) to skip the lookup.

    Returns
    -------
    dict | None
        Keys: ``name``, ``ready``, ``entity_name``, ``entity_version``,
        ``inference_table``, ``enabled``, ``deployed_at`` (ISO UTC, when the live config last
        changed).
    """
    if not endpoint_name:
        return None

    ep = w.serving_endpoints.get(endpoint_name)

    # Served entity (first entry): live config first, else the pending rollout
    served_entities = _served_entities(ep)
    first_entity = served_entities[0] if served_entities else None
    entity_name = getattr(first_entity, "entity_name", None)
    entity_version = getattr(first_entity, "entity_version", None)

    # AI Gateway inference table config
    ai_gateway = getattr(ep, "ai_gateway", None)
    itc = getattr(ai_gateway, "inference_table_config", None)
    if itc is not None:
        cat = getattr(itc, "catalog_name", None)
        sch = getattr(itc, "schema_name", None)
        prefix = getattr(itc, "table_name_prefix", None)
        enabled = getattr(itc, "enabled", None)
        inference_table = (
            f"{cat}.{sch}.{prefix}_payload" if (cat and sch and prefix) else None
        )
    else:
        inference_table = None
        enabled = None

    state = getattr(ep, "state", None)
    ready = str(getattr(state, "ready", None))
    # E-23 Appendix 1 "date of deployment into production": when the live config last changed
    # (the served version's rollout). Epoch milliseconds from the API.
    updated = getattr(ep, "last_updated_timestamp", None) or getattr(ep, "creation_timestamp", None)
    deployed_at = None
    if isinstance(updated, (int, float)) and updated > 0:
        deployed_at = (dt.datetime.fromtimestamp(updated / 1000, tz=dt.UTC)
                       .isoformat(timespec="seconds"))

    return {
        "name": endpoint_name,
        "ready": ready,
        "entity_name": entity_name,
        "entity_version": entity_version,
        "inference_table": inference_table,
        "enabled": enabled,
        "deployed_at": deployed_at,
        "security": _security(w, ep, ai_gateway, first_entity, bool(inference_table and enabled)),
    }


BROAD_GROUPS = {"users", "account users"}


def _security(w, ep, ai_gateway, entity, logging_on: bool) -> dict:
    """Pre-deployment security evidence for a served model (E-23 3.5; OSFI B-13): AI Gateway
    guardrails and rate limits, inference logging, endpoint access, and an external provider."""
    g = getattr(ai_gateway, "guardrails", None)
    sides = [getattr(g, "input", None), getattr(g, "output", None)] if g else []
    guardrails = any(getattr(p, "safety", None) or getattr(p, "pii", None)
                     or getattr(p, "invalid_keywords", None) or getattr(p, "valid_topics", None)
                     for p in sides if p is not None)
    pii = any(getattr(getattr(p, "pii", None), "behavior", None) for p in sides if p is not None)
    broad = None
    with contextlib.suppress(Exception):  # permissions need CAN_MANAGE; unknown stays None
        acl = w.serving_endpoints.get_permissions(ep.id).access_control_list or []
        broad = any((getattr(a, "group_name", None) or "").lower() in BROAD_GROUPS for a in acl)
    ext = getattr(entity, "external_model", None)
    return {
        "guardrails": bool(guardrails),
        "pii_guardrail": bool(pii),
        "rate_limited": bool(getattr(ai_gateway, "rate_limits", None)),
        "inference_logging": logging_on,
        "broad_access": broad,
        "external_provider": str(getattr(ext, "provider", "") or "") or None,
    }


def endpoint_index(w) -> dict[str, str]:
    """Map each served entity name to the first endpoint that serves it.

    One ``list()`` call, plus a ``get()`` only for endpoints whose summary has no served
    entities or is mid-update, so a model on its first rollout is not seen as unserved.
    """
    index: dict[str, str] = {}
    for ep in w.serving_endpoints.list():
        for name in served_entity_names(w, ep):
            index.setdefault(name, ep.name)
    return index


def alert_index(w) -> list[dict]:
    """Every Databricks SQL alert the caller can see: the native breach thresholds (E-23 3.6).

    One ``list_alerts`` call per refresh. An alert counts for a model when its query or
    description names one of the model's monitored tables, their metric tables, or the model
    itself (see ``harvest.alerts_for``). ``state`` is the last evaluation: ``TRIGGERED`` is a
    breach. An API failure (for example, no SQL alerts entitlement) yields ``[]``.
    """
    out: list[dict] = []
    api = getattr(w, "alerts_v2", None)
    if api is None:
        return out
    try:
        for a in api.list_alerts():
            if str(getattr(a, "lifecycle_state", "") or "").upper().endswith("DELETED"):
                continue
            ev = getattr(a, "evaluation", None)
            state = getattr(getattr(ev, "state", None), "value", None) or str(
                getattr(ev, "state", None) or "UNKNOWN")
            out.append({
                "id": getattr(a, "id", None),
                "name": getattr(a, "display_name", None),
                "state": state.upper(),
                "text": " ".join(filter(None, [getattr(a, "query_text", None),
                                               getattr(a, "custom_description", None)])),
            })
    except Exception as e:  # noqa: BLE001 - alerts are optional evidence
        print(f"WARNING: SQL alerts not read ({type(e).__name__}); breach checks see none")
    return out


# ---------------------------------------------------------------------------
# E — Lakehouse monitor reader (databricks-sdk)
# ---------------------------------------------------------------------------


def read_monitor(w, table_name: str) -> dict | None:
    """Return the data-quality monitor summary for one fully qualified table, or ``None``.

    Uses the same ``w.data_quality`` API the samples create monitors with: the table's UC
    ``table_id`` (``w.tables.get``) keys ``get_monitor(object_type="table", ...)``. A table
    that no longer exists, or has no monitor (never created, or deleted), returns ``None``.

    Returns
    -------
    dict | None
        Keys: ``table_name``, ``status``, ``profile_metrics_table``,
        ``drift_metrics_table``, ``problem_type``.
    """
    try:
        table_id = w.tables.get(table_name).table_id
        monitor = w.data_quality.get_monitor(object_type="table", object_id=table_id)
    except NotFound:
        return None
    cfg = getattr(monitor, "data_profiling_config", None)
    if cfg is None:
        return None
    inf_log = getattr(cfg, "inference_log", None)
    return {
        "table_name": table_name,
        "status": str(getattr(cfg, "status", None)),
        "profile_metrics_table": getattr(cfg, "profile_metrics_table_name", None),
        "drift_metrics_table": getattr(cfg, "drift_metrics_table_name", None),
        "problem_type": str(getattr(inf_log, "problem_type", None)) if inf_log else None,
    }

"""Pure assembler: turns reader-output dicts into MRM registry records.

All functions are pure (no I/O, no mlflow/spark imports).  They consume
plain ``dict`` objects from the reader layer and produce flat ``dict``
objects ready for the write layer to persist into the three registry tables:
``model_inventory``, ``lineage_edges``, and ``monitoring_snapshots``.
"""

from __future__ import annotations

from osfi_mrm import tags

# ---------------------------------------------------------------------------
# model_key — stable, idempotent identifier
# ---------------------------------------------------------------------------


def model_key(
    catalog: str,
    schema: str,
    registered_model_name: str | None = None,
    experiment_name: str | None = None,
    experiment_id: str | None = None,
) -> str:
    """Return a stable model key for the MRM registry.

    For registered models the key is the fully-qualified model name as given
    (e.g. ``c.s.pd_classifier``).  For experiment-only models the key is
    ``"{catalog}.{schema}.exp:{leaf}@{experiment_id}"`` where *leaf* is the last
    path segment of *experiment_name* (e.g. ``/Shared/experiments/claims_glm`` →
    ``claims_glm``). The experiment id is always appended, so two experiments with
    the same leaf never share a key and a key never changes when a namesake
    experiment appears or disappears.

    Parameters
    ----------
    catalog:
        Unity Catalog catalog name.
    schema:
        Unity Catalog schema name.
    registered_model_name:
        Fully-qualified registered model name.  Takes priority when supplied.
    experiment_name:
        MLflow experiment path (e.g. ``/Shared/experiments/claims_glm``).
        Used only when *registered_model_name* is ``None``.
    experiment_id:
        MLflow experiment id; required with *experiment_name*.

    Returns
    -------
    str
        Stable model key — never includes a run_id.
    """
    if registered_model_name is not None:
        return registered_model_name
    if experiment_name is not None:
        if not experiment_id:
            raise ValueError("experiment-only model_key needs experiment_id")
        leaf = experiment_name.rstrip("/").rsplit("/", 1)[-1]
        return f"{catalog}.{schema}.exp:{leaf}@{experiment_id}"
    raise ValueError("Supply at least one of registered_model_name or experiment_name.")


# ---------------------------------------------------------------------------
# build_inventory_record — one model_inventory row
# ---------------------------------------------------------------------------

#: Canonical column order for model_inventory (all keys always present).
_INVENTORY_COLUMNS = (
    "model_key",
    "catalog",
    "schema",
    "use_case",
    "registered_model_name",
    "model_version",
    "champion_version",
    "model_type",
    "owner",
    "experiment_id",
    "run_id",
    "endpoint_name",
    "inference_table",
    "monitor_tables",
    "uc_functions",
    "registration_status",
    "harvested_at",
    "details",
)


def build_inventory_record(
    *,
    catalog: str,
    schema: str,
    use_case: str,
    registry: dict | None = None,
    run: dict | None = None,
    serving: dict | None = None,
    monitors: list[dict] | None = None,
    functions: list[str] | None = None,
    resources: dict | None = None,
    experiment_name: str | None = None,
    model_key_override: str | None = None,
    risk_tier: str | None = None,
    harvested_at: str,
) -> dict:
    """Build one ``model_inventory`` row as a flat dict.

    All 18 canonical columns are always present; absent assets are ``None``.

    Parameters
    ----------
    catalog, schema, use_case:
        Provenance and business context.
    registry:
        UC registered-model dict (shape: ``{"name", "champion_version",
        "tags": {"model_type": ...}, ...}``).  ``None`` for unregistered models.
    run:
        MLflow run dict (shape: ``{"run_id", "experiment_id", "params",
        "metrics", "tags", "dataset_inputs"}``).
    serving:
        Serving-endpoint summary dict (``{"name", "inference_table", ...}``)
        for the model's OWN endpoint. When absent, ``endpoint_name`` is
        ``None`` — a resources serving endpoint (e.g. an agent's LLM) is a
        dependency captured as a lineage edge, not the model's endpoint.
    model_key_override:
        When supplied (by the orchestrator), used verbatim as ``model_key``
        so inventory, edges, and snapshots share one derivation.
    monitors:
        List of monitor summary dicts.
    functions:
        Explicit UC function name list (overrides *resources*).
    resources:
        Databricks asset bundle ``resources`` block
        (shape: ``{"databricks": {"serving_endpoint": [...], "function": [...]}}}``).
    risk_tier:
        Governance risk tier (``mrm_risk_tier`` tag); written to
        ``details["risk_tier"]`` when set.
    harvested_at:
        ISO-8601 timestamp string of the harvest run.

    Returns
    -------
    dict
        One row with exactly the columns in ``_INVENTORY_COLUMNS``.
    """
    run_tags: dict = (run or {}).get("tags", {})

    # --- registry-anchored fields ---
    if registry is not None:
        registered_model_name: str | None = registry.get("name")
        model_version: str | None = registry.get("model_version")
        champion_version: str | None = registry.get("champion_version")
        # model_type may live at the version level (e.g. an agent) or the
        # registered-model level (e.g. a simulation), or fall back to the run
        # tag — read all three, most specific first.
        model_type: str | None = tags.first(
            "model_type", registry.get("version_tags"), registry.get("tags"), run_tags
        )
        registration_status: str | None = "registered"
        owner: str | None = registry.get("owner")
    else:
        registered_model_name = None
        model_version = None
        champion_version = None
        model_type = tags.first("model_type", run_tags)
        registration_status = run_tags.get("registration_status")
        owner = tags.first("owner", run_tags)

    # --- stable key ---
    # Prefer the orchestrator-supplied key so inventory, edges, and snapshots
    # share ONE derivation. Otherwise derive it the same way: registered → FQN;
    # unregistered → the experiment-name leaf (fall back to use_case only when
    # the experiment path was not supplied).
    if model_key_override is not None:
        mk = model_key_override
    elif registered_model_name is not None:
        mk = model_key(catalog, schema, registered_model_name=registered_model_name)
    else:
        mk = model_key(catalog, schema, experiment_name=experiment_name or use_case,
                       experiment_id=(run or {}).get("experiment_id"))

    # --- run fields ---
    run_id: str | None = (run or {}).get("run_id")
    experiment_id: str | None = (run or {}).get("experiment_id")

    # --- serving / endpoint ---
    # endpoint_name is the model's OWN serving endpoint (from the serving
    # reader). It is NOT taken from the resources graph: a resource serving
    # endpoint (e.g. the LLM an agent calls) is a dependency captured as a
    # lineage edge, not the model's serving endpoint. None when the model is
    # not served on its own endpoint.
    db_resources = (resources or {}).get("databricks", {}) if resources else {}
    if serving is not None:
        endpoint_name: str | None = serving.get("name")
        inference_table: str | None = serving.get("inference_table")
    else:
        endpoint_name = None
        inference_table = None

    # --- monitor tables ---
    if monitors is not None:
        monitor_tables: list[str] | None = [
            m["table_name"] for m in monitors if m.get("table_name")
        ] or None
    else:
        monitor_tables = None

    # --- UC functions ---
    if functions is not None:
        uc_functions: list[str] | None = functions or None
    else:
        funcs = db_resources.get("function", [])
        uc_functions = [f["name"] for f in funcs] if funcs else None

    # --- details (written as VARIANT by the write layer) ---
    identity_tags = ((registry or {}).get("version_tags"), (registry or {}).get("tags"), run_tags)
    details: dict = {"model_class": tags.first("model_class", *identity_tags) or "mlflow_ml"}
    target = tags.first("serving_target", *identity_tags)
    if target:
        details["serving_target"] = target
    revision = tags.first("model_revision", *identity_tags)
    if revision:
        details["model_revision"] = revision
    if resources is not None:
        details["resources"] = resources
    upstream = tags.first("upstream_models", run_tags, (registry or {}).get("tags"))
    if upstream:
        details["upstream_models"] = upstream
    config_fp = tags.first(
        "config_fingerprint", run_tags, (registry or {}).get("tags")
    ) or (run or {}).get("params", {}).get("config_fingerprint")
    if config_fp:
        details["config_fingerprint"] = config_fp
    if risk_tier:
        details["risk_tier"] = risk_tier

    return {
        "model_key": mk,
        "catalog": catalog,
        "schema": schema,
        "use_case": use_case,
        "registered_model_name": registered_model_name,
        "model_version": model_version,
        "champion_version": champion_version,
        "model_type": model_type,
        "owner": owner,
        "experiment_id": experiment_id,
        "run_id": run_id,
        "endpoint_name": endpoint_name,
        "inference_table": inference_table,
        "monitor_tables": monitor_tables,
        "uc_functions": uc_functions,
        "registration_status": registration_status,
        "harvested_at": harvested_at,
        "details": details,
    }


# ---------------------------------------------------------------------------
# build_lineage_edges — list[lineage_edges row]
# ---------------------------------------------------------------------------


def build_lineage_edges(
    *,
    model_key: str,
    run: dict | None = None,
    resources: dict | None = None,
    registry_tags: dict | None = None,
    harvested_at: str,
) -> list[dict]:
    """Build ``lineage_edges`` rows for a model.

    Data edges come from ``run["dataset_inputs"]`` (provenance ``"native"``).
    Model edges come from the ``upstream_models`` tag (run tags, then *registry_tags*;
    ``mrm_``-prefixed key first, see :mod:`osfi_mrm.tags`) and from the
    Databricks resource blocks (serving endpoints + UC functions); all model
    edges carry provenance ``"asserted"``.

    Parameters
    ----------
    model_key:
        Stable model key (source of each edge).
    run:
        MLflow run dict.  May omit ``"params"`` / ``"metrics"`` keys.
    resources:
        Databricks asset bundle resources block.
    registry_tags:
        Tags of the UC registered model, read after the run tags.
    harvested_at:
        ISO-8601 harvest timestamp.

    Returns
    -------
    list[dict]
        Each dict has keys: ``model_key, edge_type, target, provenance,
        context, harvested_at``.
    """
    edges: list[dict] = []

    def _edge(edge_type: str, target: str, provenance: str, context: str) -> dict:
        return {
            "model_key": model_key,
            "edge_type": edge_type,
            "target": target,
            "provenance": provenance,
            "context": context,
            "harvested_at": harvested_at,
        }

    upstream = tags.first("upstream_models", (run or {}).get("tags"), registry_tags)
    if upstream:
        edges.append(_edge("model", upstream, "asserted", "upstream_model"))

    if run is not None:
        # Data edges from MLflow dataset inputs
        for ds in run.get("dataset_inputs", []):
            delta_table = ds.get("delta_table_name")
            if delta_table:
                edges.append(
                    _edge("data", delta_table, "native", ds.get("context") or "training_input")
                )

    if resources is not None:
        db = resources.get("databricks", {})
        for ep in db.get("serving_endpoint", []):
            edges.append(_edge("model", ep["name"], "asserted", "serving_endpoint"))
        for fn in db.get("function", []):
            edges.append(_edge("model", fn["name"], "asserted", "uc_function"))

    return edges


# ---------------------------------------------------------------------------
# build_monitoring_snapshots — list[monitoring_snapshots row]
# ---------------------------------------------------------------------------


def build_monitoring_snapshots(
    *,
    model_key: str,
    monitors: list[dict] | None = None,
    eval_metrics: dict[str, float] | None = None,
    harvested_at: str,
) -> list[dict]:
    """Build ``monitoring_snapshots`` rows for a model.

    Rows are produced from two sources:

    * **monitors** — each entry is a monitor summary dict with a ``"source"``
      key (``"monitor_profile"`` or ``"monitor_drift"``) and a ``"metrics"``
      sub-dict of ``{metric_name: value}`` pairs, plus optional
      ``"window_start"`` / ``"window_end"``.
    * **eval_metrics** — flat ``{metric_name: float}`` dict from a GenAI
      evaluation run; each entry becomes one row with ``source="genai_eval"``.

    Parameters
    ----------
    model_key:
        Stable model key.
    monitors:
        List of monitor summary dicts.
    eval_metrics:
        Flat evaluation metric dict (e.g. ``{"stays_advisory/mean": 1.0}``).
    harvested_at:
        ISO-8601 harvest timestamp.

    Returns
    -------
    list[dict]
        Each dict has keys: ``model_key, source, metric_name, metric_value,
        window_start, window_end, harvested_at``.
    """
    snaps: list[dict] = []

    if monitors is not None:
        for m in monitors:
            source = m.get("source", "monitor_profile")
            window_start = m.get("window_start")
            window_end = m.get("window_end")
            for metric_name, metric_value in m.get("metrics", {}).items():
                snaps.append(
                    {
                        "model_key": model_key,
                        "source": source,
                        "metric_name": metric_name,
                        "metric_value": float(metric_value),
                        "window_start": window_start,
                        "window_end": window_end,
                        "harvested_at": harvested_at,
                    }
                )

    if eval_metrics is not None:
        for metric_name, metric_value in eval_metrics.items():
            snaps.append(
                {
                    "model_key": model_key,
                    "source": "genai_eval",
                    "metric_name": metric_name,
                    "metric_value": float(metric_value),
                    "window_start": None,
                    "window_end": None,
                    "harvested_at": harvested_at,
                }
            )

    return snaps

"""Harvest orchestration: reader fan-out per target, pure assembly, batched lookups.

Serving endpoints are listed once per run. Monitors are looked up directly on each
model's candidate tables (its inference table and the fully qualified tables it
declares in ``mrm_monitored_tables``, in any schema), cached per table across the run.
UC functions come from the model's own MLmodel ``resources`` block, never from a
schema listing.
"""

from __future__ import annotations

from osfi_mrm import tags
from osfi_mrm.harvest import assemble, documentation, readers
from osfi_mrm.harvest.attribution import declared_monitored_tables

# Governed MRM tags harvested into ``details`` (key -> fsi-mrm alias). Kept deliberately small:
# each one is an input to a risk rating or a review trigger that E-23 (2.2, 3.4) names.
GOVERNED_TAGS = {
    "materiality": "model_materiality",
    "complexity": "model_complexity",
    "review_status": "model_review",
}

def _find_eval_metrics(client, experiment_id: str) -> dict[str, float] | None:
    """Search for a GenAI eval run in *experiment_id* and return its metrics.

    Detection: the first run (most recent start time) whose metric names
    contain ``"/mean"`` (e.g. ``stays_advisory/mean``) is treated as the
    eval run.  Returns the full ``{metric_name: float}`` dict for that run,
    or ``None`` if no such run exists.
    """
    runs = client.search_runs(
        experiment_ids=[experiment_id],
        order_by=["attributes.start_time DESC"],
        max_results=50,
    )
    for run in runs:
        metrics: dict[str, float] = dict(run.data.metrics)
        if any("/mean" in k for k in metrics):
            return metrics
    return None


def _liveness(spark, monitors: list[dict]) -> list[dict] | None:
    if not monitors or spark is None:
        return None
    snaps: list[dict] = []
    for m in monitors:
        for key, source, metric in (
            ("profile_metrics_table", "monitor_profile", "profile_metrics_rows"),
            ("drift_metrics_table", "monitor_drift", "drift_metrics_rows"),
        ):
            table = m.get(key)
            # A new monitor's metric tables appear only after its first refresh; until then the
            # monitor is not credited (no snapshot) and the model is still harvested.
            if table and spark.catalog.tableExists(table):
                snaps.append({"source": source, "metrics": {metric: spark.table(table).count()}})
    return snaps


ORIGINS = ("internal", "vendor", "open_source", "third_party_data")
STATUSES = ("active", "decommissioned")


def _lifecycle(details: dict, *tag_dicts) -> None:
    """Native lifecycle tags (E-23 3.6), set on the UC registered model or version.

    * ``mrm_status``: ``active`` (default) or ``decommissioned``. A decommissioned model stays in
      the inventory (E-23 2.1: "inclusive of decommissioned models") until it is deleted.
    * ``mrm_retain_until``: when a decommissioned model may be deleted (benchmark / fallback).
    * ``mrm_fallback``: the contingency for unavailability or failure (a model URI or procedure).
    """
    status = (tags.first("status", *tag_dicts) or "active").strip().lower()
    details["status"] = status if status in STATUSES else f"other:{status[:40]}"
    for key in ("retain_until", "decommission_reason", "fallback"):
        value = tags.first(key, *tag_dicts)
        if value:
            details[key] = value[:500]


def alerts_for(alerts: list[dict], names: list, tables: list, monitors: list | None) -> list[dict]:
    """The SQL alerts that watch this model: its name, its tables, or its monitor metric tables.

    Matching is on the alert's query text and description (case-insensitive), so an alert written
    against ``<table>_profile_metrics`` or naming the model counts. Returns ``[{name, state}]``.
    """
    needles = {str(n).lower() for n in names if n}
    needles |= {str(t).lower() for t in tables if t}
    for m in monitors or []:
        needles |= {str(m.get(k)).lower() for k in ("profile_metrics_table", "drift_metrics_table")
                    if m.get(k)}
    out = []
    for a in alerts:
        text = (a.get("text") or "").lower()
        if any(n and n in text for n in needles):
            out.append({"name": a.get("name"), "state": a.get("state"), "id": a.get("id")})
    return out


def _appendix1(details: dict, registry, run, serving, *tag_dicts) -> None:
    """E-23 Appendix 1 fields the platform can evidence: developer, origin, deployment date.

    * ``developer``: ``mrm_developer`` tag, else the champion version's creator, else the run's.
    * ``origin``: ``mrm_model_origin`` tag (internal, vendor, open_source, third_party_data).
      Not guessed: left unset when untagged, so the gap is visible.
    * ``deployed_at``: ``mrm_deployed_on`` tag (YYYY-MM-DD), else when the serving endpoint's
      live config last changed. Unset for models that are not served.
    """
    developer = (tags.first("developer", *tag_dicts) or (registry or {}).get("developer")
                 or (run or {}).get("user_id"))
    if developer:
        details["developer"] = developer
    origin = (tags.first("model_origin", *tag_dicts) or "").strip().lower()
    if origin:
        details["origin"] = origin if origin in ORIGINS else f"other:{origin[:40]}"
    deployed = tags.first("deployed_on", *tag_dicts) or (serving or {}).get("deployed_at")
    if deployed:
        details["deployed_at"] = deployed


def monitors_for(w, candidates: list[str], cache: dict[str, dict | None]) -> list[dict]:
    """Monitors on *candidates* (in order, de-duplicated), looked up once per table."""
    owned = []
    for table in dict.fromkeys(candidates):
        if table not in cache:
            cache[table] = readers.read_monitor(w, table)
        if cache[table] is not None:
            owned.append(cache[table])
    return owned


def harvest_target(client, w, target: dict, harvested_at: str, *, spark=None,
                   monitor_cache: dict[str, dict | None],
                   endpoints: dict[str, str], alerts: list[dict] | None = None) -> dict:
    """Harvest one discovered target into ``{"inventory", "edges", "snapshots"}``."""
    catalog, schema = target["catalog"], target["schema"]
    mk = target_key(target)

    registry = resources = serving = mlmodel = None
    if target.get("registered_model_name"):
        name = target["registered_model_name"]
        registry = readers.read_registry(client, name, w=w)
        run_id = registry.get("run_id") or target.get("run_id")
        run = readers.read_run(client, run_id) if run_id else None
        if registry.get("model_id"):
            mlmodel = readers.read_mlmodel(client, registry["model_id"])
            resources = (mlmodel or {}).get("resources") or None
        serving = readers.read_serving(w, endpoints.get(name))
    else:
        run = readers.read_run(client, target["run_id"])

    reg_tags = (registry or {}).get("tags")
    ver_tags = (registry or {}).get("version_tags")
    run_tags = (run or {}).get("tags")

    inference_table = (serving or {}).get("inference_table")
    owned = monitors_for(
        w,
        ([inference_table] if inference_table else [])
        + declared_monitored_tables(ver_tags, reg_tags, run_tags),
        monitor_cache,
    )

    model_type = tags.first("model_type", ver_tags, reg_tags, run_tags)
    eval_metrics = None
    experiment_id = (run or {}).get("experiment_id")
    if model_type == "agent" and experiment_id:
        eval_metrics = _find_eval_metrics(client, experiment_id)

    inventory = assemble.build_inventory_record(
        catalog=catalog, schema=schema, use_case=target["use_case"],
        registry=registry, run=run, serving=serving, monitors=owned or None,
        functions=None, resources=resources, experiment_name=target.get("experiment_name"),
        model_key_override=mk, harvested_at=harvested_at,
        risk_tier=tags.first("risk_tier", ver_tags, reg_tags, run_tags),
    )
    # Governed MRM tags (see docs/bring-your-own-models.md); fsi-mrm's model_* names also resolve.
    for key, alias in GOVERNED_TAGS.items():
        value = tags.first(key, ver_tags, reg_tags, run_tags) or tags.first(
            alias, ver_tags, reg_tags, run_tags)
        if value:
            inventory["details"][key] = value
    _appendix1(inventory["details"], registry, run, serving, ver_tags, reg_tags, run_tags)
    _lifecycle(inventory["details"], ver_tags, reg_tags, run_tags)
    mine = alerts_for(alerts or [], [mk, target.get("registered_model_name")],
                      [inference_table, *declared_monitored_tables(ver_tags, reg_tags, run_tags)],
                      owned)
    if mine:
        inventory["details"]["alerts"] = mine
        breached = sorted({a["name"] or a["id"] for a in mine if a.get("state") == "TRIGGERED"})
        if breached:
            inventory["details"]["breached_alerts"] = breached
    inventory["details"]["alert_count"] = len(mine)
    edges = assemble.build_lineage_edges(model_key=mk, run=run, resources=resources,
                                         registry_tags=reg_tags, harvested_at=harvested_at)
    snapshots = assemble.build_monitoring_snapshots(
        model_key=mk, monitors=_liveness(spark, owned), eval_metrics=eval_metrics,
        harvested_at=harvested_at)
    doc = documentation.collect(client, w, model_key=mk, registry=registry, run=run,
                                mlmodel=mlmodel, harvested_at=harvested_at)
    return {"inventory": inventory, "edges": edges, "snapshots": snapshots,
            "documentation": doc}


def target_key(target: dict) -> str:
    return target.get("model_key") or assemble.model_key(
        target["catalog"], target["schema"],
        registered_model_name=target.get("registered_model_name"),
        experiment_name=target.get("experiment_name"), experiment_id=target.get("experiment_id"))


def harvest_targets(client, w, targets: list[dict], harvested_at: str, spark=None,
                    failures: list | None = None) -> list[dict]:
    """Harvest all targets, listing endpoints once and looking each monitor up once.

    A target that fails is skipped with a warning and appended to *failures* as
    ``(model_key, error)``; the other targets are still harvested.
    """
    failures = failures if failures is not None else []
    if not targets:
        return []
    endpoints = readers.endpoint_index(w)
    alerts = readers.alert_index(w)
    monitor_cache: dict[str, dict | None] = {}
    records = []
    for t in targets:
        try:
            records.append(harvest_target(client, w, t, harvested_at, spark=spark,
                                          monitor_cache=monitor_cache, endpoints=endpoints,
                                          alerts=alerts))
        except Exception as e:  # noqa: BLE001 # one bad model must not abort the refresh
            mk = target_key(t)
            print(f"WARNING: harvest skipped {mk}: {type(e).__name__}: {e}")
            failures.append((mk, e))
            if not t.get("registered_model_name") and t.get("experiment_id"):
                # also protect the experiment's existing row(s) whatever key they carry
                failures.append((f"experiment:{t['experiment_id']}", e))
    return records

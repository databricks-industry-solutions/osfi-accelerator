"""Recurring refresh: resolve scopes, discover, harvest, write, prune stale models."""

from __future__ import annotations

from osfi_mrm.config import Scope, Settings, parse_scopes
from osfi_mrm.discovery import discover
from osfi_mrm.harvest.harvest import harvest_targets
from osfi_mrm.harvest.write import write_records


def effective_scopes(settings: Settings, extra: list[str]) -> list[Scope]:
    """Bundle scopes first, then table scopes, de-duplicated."""
    scopes = list(settings.discovery_scopes)
    for s in parse_scopes(",".join(extra)):
        if s not in scopes:
            scopes.append(s)
    return scopes


COVERAGE_LIMIT = 10000


def coverage_rows(models, inventoried: set[str], scopes: list[Scope], checked_at: str) -> list[dict]:
    """UC registered models the caller can see that are not in the inventory (E-23 2.1).

    *models* are ``registered_models.list()`` items. ``reason`` is ``outside_scope`` (no
    discovery scope covers the schema) or ``in_scope_not_inventoried`` (excluded with
    ``mrm_exclude``, or its harvest failed this run). The list is the survey E-23 asks for:
    every model is either inventoried, or here with a reason to triage.
    """
    out = []
    for m in models:
        name = getattr(m, "full_name", None)
        if not name or name in inventoried:
            continue
        cat, sch = getattr(m, "catalog_name", None), getattr(m, "schema_name", None)
        inside = any(s.contains(cat, sch) for s in scopes)
        out.append({"model_name": name, "catalog": cat, "schema": sch,
                    "owner": getattr(m, "owner", None),
                    "comment": (getattr(m, "comment", None) or "")[:500] or None,
                    "reason": "in_scope_not_inventoried" if inside else "outside_scope",
                    "checked_at": checked_at})
        if len(out) >= COVERAGE_LIMIT:
            break
    return out


def write_coverage(spark, w, settings: Settings, scopes: list[Scope], checked_at: str) -> int:
    """Replace ``coverage_gaps``. A failure is reported, never fatal: it is a report."""
    try:
        return _write_coverage(spark, w, settings, scopes, checked_at)
    except Exception as e:  # noqa: BLE001 - coverage must not fail the refresh
        print(f"WARNING: coverage report skipped: {type(e).__name__}: {e}")
        return 0


def _write_coverage(spark, w, settings: Settings, scopes: list[Scope], checked_at: str) -> int:
    from pyspark.sql.types import StringType, StructField, StructType, TimestampType

    from osfi_mrm.harvest.write import _ts

    models = list(w.registered_models.list(max_results=1000))
    inventoried = {r["registered_model_name"] for r in spark.sql(
        f"SELECT registered_model_name FROM {settings.table('model_inventory')} "
        "WHERE registered_model_name IS NOT NULL").collect()}
    rows = coverage_rows(models, inventoried, scopes, checked_at)
    names = ("model_name", "catalog", "schema", "owner", "comment", "reason")
    schema = StructType([StructField(n, StringType(), True) for n in names]
                        + [StructField("checked_at", TimestampType(), True)])
    data = [{**{n: r[n] for n in names}, "checked_at": _ts(checked_at)} for r in rows]
    spark.createDataFrame(data, schema=schema).write.mode("overwrite").option(
        "overwriteSchema", "true").saveAsTable(settings.table("coverage_gaps"))
    return len(rows)


def stale_keys(existing: list[dict], scopes: list[Scope], discovered: set[str]) -> list[str]:
    """Inventory keys inside any scope that were not discovered this run."""
    return sorted(
        r["model_key"]
        for r in existing
        if r["model_key"] not in discovered
        and any(s.contains(r["catalog"], r["schema"]) for s in scopes)
    )


def protected_keys(existing: list[dict], failures: list[tuple[str, Exception]]) -> set[str]:
    """Registry keys that must not be pruned because discovery or harvest failed for them.

    Failure keys are model keys, ``experiment:<id>`` (an experiment-only model),
    ``experiments:*`` (the experiment search failed: every experiment-only row), or
    ``schema:<cat>.<schema>`` / ``scope:<scope>`` (nothing in it could be listed).
    """
    failed = {k for k, _ in failures}
    keep = {k for k in failed
            if not k.startswith(("experiment:", "experiments:", "schema:", "scope:"))}
    for r in existing:
        cat, sch = r["catalog"], r["schema"]
        if (r["model_key"] in failed
                or f"schema:{cat}.{sch}" in failed
                or f"scope:{cat}" in failed or f"scope:{cat}.{sch}" in failed
                or (not r.get("registered_model_name")
                    and ("experiments:*" in failed
                         or f"experiment:{r.get('experiment_id')}" in failed))):
            keep.add(r["model_key"])
    return keep


def prunable_scopes(scopes: list[Scope], existing: list[dict], targets: list[dict]) -> list[Scope]:
    """Scopes safe to prune: a scope with registry rows but no discovered target this run is
    more likely unreadable (permissions, a typo, an outage) than empty, so it is skipped."""
    out = []
    for s in scopes:
        rows = sum(1 for r in existing if s.contains(r["catalog"], r["schema"]))
        if rows and not any(s.contains(t["catalog"], t["schema"]) for t in targets):
            print(f"WARNING: not pruning scope {s}: it has {rows} registry row(s) but discovery "
                  "found no models in it this run (check permissions or the scope name)")
            continue
        out.append(s)
    return out


def run_refresh(spark, client, w, settings: Settings, harvested_at: str) -> dict:
    from osfi_mrm.scope_ops import active_scopes, remove_model

    scopes = effective_scopes(settings, active_scopes(spark, settings))
    failures: list[tuple[str, Exception]] = []
    targets = discover(client, w, scopes, failures)
    records = harvest_targets(client, w, targets, harvested_at, spark=spark, failures=failures)
    write_records(spark, settings.catalog, settings.registry_schema, records)

    existing = [
        r.asDict()
        for r in spark.sql(
            "SELECT model_key, catalog, `schema`, experiment_id, registered_model_name "
            f"FROM {settings.table('model_inventory')}"
        ).collect()
    ]
    discovered = {r["inventory"]["model_key"] for r in records}
    pruned = stale_keys(existing, prunable_scopes(scopes, existing, targets),
                        discovered | protected_keys(existing, failures))
    for key in pruned:
        remove_model(spark, settings, key, reason="left_scope")
    uncovered = write_coverage(spark, w, settings, scopes, harvested_at) if w is not None else 0
    return {"scopes": [str(s) for s in scopes], "models": len(records), "pruned": len(pruned),
            "failed": sorted({k for k, _ in failures}), "not_inventoried": uncovered}

"""Recurring refresh: resolve scopes, discover, harvest, write, prune stale models."""

from __future__ import annotations

from osfi_mrm.config import Scope, Settings, parse_scopes
from osfi_mrm.discovery import discover
from osfi_mrm.harvest.harvest import harvest_targets
from osfi_mrm.harvest.write import write_records
from osfi_mrm.registry.ops import model_purge_statements


def effective_scopes(settings: Settings, extra: list[str]) -> list[Scope]:
    """Bundle scopes first, then table scopes, de-duplicated."""
    scopes = list(settings.discovery_scopes)
    for s in parse_scopes(",".join(extra)):
        if s not in scopes:
            scopes.append(s)
    return scopes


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
    from osfi_mrm.scope_ops import active_scopes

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
        for stmt in model_purge_statements(settings.catalog, settings.registry_schema):
            spark.sql(stmt, args={"model_key": key})
    return {"scopes": [str(s) for s in scopes], "models": len(records), "pruned": len(pruned),
            "failed": sorted({k for k, _ in failures})}

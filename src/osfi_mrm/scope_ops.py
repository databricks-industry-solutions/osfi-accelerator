"""Runtime scope management for the registry (driven by notebooks/manage_scope.py)."""

from __future__ import annotations

from osfi_mrm.config import Scope, Settings, parse_scopes
from osfi_mrm.registry.ops import model_purge_statements, model_retire_statement


def active_scopes(spark, settings: Settings) -> list[str]:
    rows = spark.sql(f"SELECT scope FROM {settings.table('harvest_scopes')} WHERE active").collect()
    return [r["scope"] for r in rows]


def add_scope(spark, settings: Settings, scope: str, added_by: str | None) -> None:
    """Insert or reactivate a runtime scope (validated; values bound, not interpolated)."""
    [parsed] = parse_scopes(scope)  # validates; exactly one scope expected
    spark.sql(
        f"""MERGE INTO {settings.table('harvest_scopes')} t
        USING (SELECT :scope AS scope, :added_by AS added_by) s ON t.scope = s.scope
        WHEN MATCHED THEN UPDATE SET t.active = true, t.added_at = current_timestamp(),
            t.added_by = s.added_by
        WHEN NOT MATCHED THEN INSERT (scope, active, added_at, added_by)
            VALUES (s.scope, true, current_timestamp(), s.added_by)""",
        args={"scope": str(parsed), "added_by": added_by},
    )


def keys_to_purge(rows: list[dict], removed: Scope, remaining: list[Scope]) -> list[str]:
    """Keys covered by the removed scope and by no remaining scope."""
    return sorted(
        r["model_key"]
        for r in rows
        if removed.contains(r["catalog"], r["schema"])
        and not any(s.contains(r["catalog"], r["schema"]) for s in remaining)
    )


def remove_model(spark, settings: Settings, model_key: str, reason: str = "scope_removed") -> None:
    """Archive the model into ``retired_models`` (E-23 3.6), then purge it from the registry.

    An install created before ``retired_models`` existed skips the archive with a warning (re-run
    the setup job to add it) rather than leaving a model that has left scope in the inventory.
    """
    try:
        spark.sql(model_retire_statement(settings.catalog, settings.registry_schema),
                  args={"model_key": model_key, "reason": reason})
    except Exception as e:  # only a missing archive table is tolerated
        if "TABLE_OR_VIEW_NOT_FOUND" not in str(e) or "retired_models" not in str(e):
            raise
        print(f"WARNING: {model_key} not archived: retired_models is missing; re-run setup")
    for stmt in model_purge_statements(settings.catalog, settings.registry_schema):
        spark.sql(stmt, args={"model_key": model_key})


def remove_scope(spark, settings: Settings, scope: str) -> list[str]:
    """Deactivate a runtime scope and purge models no other active scope still covers.

    Bundle scopes (``discovery_scopes``) cannot be removed here; change the variable.
    """
    from osfi_mrm.refresh import effective_scopes

    [removed] = parse_scopes(scope)
    if removed in settings.discovery_scopes:
        raise ValueError(f"{removed} comes from the discovery_scopes bundle variable")
    [known] = spark.sql(
        f"SELECT count(*) AS n FROM {settings.table('harvest_scopes')} "
        "WHERE scope = :s AND active",
        args={"s": str(removed)},
    ).collect()
    if not known["n"]:
        # Still purge below: a previous remove may have deactivated it and failed mid-purge.
        print(f"WARNING: {removed} is not an active runtime scope (see the harvest_scopes "
              "table); nothing to deactivate")
    spark.sql(
        f"UPDATE {settings.table('harvest_scopes')} SET active = false WHERE scope = :s",
        args={"s": str(removed)},
    )
    remaining = effective_scopes(settings, active_scopes(spark, settings))
    rows = [
        r.asDict()
        for r in spark.sql(
            f"SELECT model_key, catalog, `schema` FROM {settings.table('model_inventory')}"
        ).collect()
    ]
    purged = keys_to_purge(rows, removed, remaining)
    for key in purged:
        remove_model(spark, settings, key)
    return purged

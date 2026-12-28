"""Idempotent foundation: schemas, registry and framework tables, the frameworks volume, views,
UC functions, comments, grants."""

from __future__ import annotations

import re

from osfi_mrm.config import Settings
from osfi_mrm.frameworks.store import (
    control_status_view_ddl,
    framework_ddl,
    framework_status_view_ddl,
)
from osfi_mrm.registry.comments import comment_statements
from osfi_mrm.registry.functions import assistant_function_ddl
from osfi_mrm.registry.genie import upsert_space
from osfi_mrm.registry.ops import (
    legacy_met_backfill_sql,
    metrics_view_ddl,
    model_facts_view_ddl,
    prevalidation_latest_view_ddl,
    scorecard_view_ddl,
    signoff_status_view_ddl,
)
from osfi_mrm.registry.ownership import (
    GENIE_SPACE_ID,
    GENIE_SPACE_PROPERTY,
    MANAGED_PROPERTY,
    MANAGED_VALUE,
    recorded_genie_space_id,
    schema_properties,
)
from osfi_mrm.registry.schema import (
    ADDED_COLUMNS,
    add_column_statements,
    evidence_packs_placeholder_ddl,
    registry_ddl,
)

# Every table the app's endpoints write (sign-off data contract 0.3, rule 6: one point of
# modification): decisions, conditions, review requests, and control attestations. Only the app's
# service principal holds MODIFY on them.
APP_WRITE_TABLES = ("signoff_decisions", "signoff_conditions", "signoff_conditions_met",
                    "signoff_submissions", "control_attestations")


def setup_statements(settings: Settings, app_principal: str | None,
                     create_evidence_packs: bool = True) -> list[str]:
    """Every setup statement, in order.

    *create_evidence_packs* adds the empty ``evidence_packs`` placeholder; ``run_setup`` sets it
    only when the configured source is ``<registry>.evidence_packs`` and nothing of that name
    exists yet. An external source is never created, commented, altered or written.
    """
    c, r = settings.catalog, settings.registry_schema
    placeholder = ([evidence_packs_placeholder_ddl(c, r)]
                   if create_evidence_packs and settings.evidence_packs_in_registry else [])
    # The ownership marker is part of CREATE, so a schema this run creates is never left
    # unmarked; an existing schema is not re-stamped (IF NOT EXISTS), and run_setup has
    # already refused one that exists without the marker.
    marker = f"WITH DBPROPERTIES ('{MANAGED_PROPERTY}' = '{MANAGED_VALUE}')"
    stmts = [
        f"CREATE SCHEMA IF NOT EXISTS {settings.registry} {marker}",
        f"CREATE SCHEMA IF NOT EXISTS {settings.samples} {marker}",
        *registry_ddl(c, r),
        *placeholder,
        *framework_ddl(c, r),
        scorecard_view_ddl(c, r),
        signoff_status_view_ddl(c, r, settings.evidence_packs),
        model_facts_view_ddl(c, r),
        metrics_view_ddl(c, r),
        prevalidation_latest_view_ddl(c, r),
        control_status_view_ddl(c, r),
        framework_status_view_ddl(c, r),
        *assistant_function_ddl(c, r),
        *comment_statements(c, r),
        # Completions that earlier versions wrote in place become mark-met events, once.
        legacy_met_backfill_sql(settings.registry, "uc"),
        # Reassert retention protection on upgrades as CREATE IF NOT EXISTS keeps properties.
        # The decision history is append-only too: no UPDATE, DELETE or MERGE can change it.
        *(f"ALTER TABLE {c}.{r}.{t} SET TBLPROPERTIES ('delta.appendOnly' = 'true')"
          for t in ("evaluation_runs", *APP_WRITE_TABLES)),
    ]
    if app_principal:
        # The app service principal's client id is injected by the bundle, never user-typed;
        # it is a UUID (so not an `identifier`), validated before interpolation.
        if not re.fullmatch(r"[0-9a-fA-F-]{36}", app_principal):
            raise ValueError(f"app_principal must be a service principal UUID: {app_principal!r}")
        stmts += [
            f"GRANT USE CATALOG ON CATALOG {c} TO `{app_principal}`",
            f"GRANT USE SCHEMA ON SCHEMA {settings.registry} TO `{app_principal}`",
            f"GRANT SELECT ON SCHEMA {settings.registry} TO `{app_principal}`",
            # Rule 6: the app writes decisions and conditions with its own credentials, so people
            # need SELECT only. Operators revoke MODIFY from people and groups (docs/signoff.md).
            *(f"GRANT SELECT, MODIFY ON TABLE {settings.registry}.{t} TO `{app_principal}`"
              for t in APP_WRITE_TABLES),
        ]
    return stmts


def evidence_packs_missing(spark, settings: Settings) -> bool:
    """True when the placeholder should be created: the source is ``<registry>.evidence_packs``
    and no table or view of that name exists. Raises when an external source is configured but
    absent, so a misconfigured name fails setup instead of silently reading nothing."""
    if spark.catalog.tableExists(settings.evidence_packs):
        return False
    if settings.evidence_packs_in_registry:
        return True
    raise ValueError(
        f"evidence_packs source {settings.evidence_packs} does not exist. Publish it first, or "
        "leave evidence_packs blank to use a placeholder in the registry schema."
    )


def migrate_columns(spark, settings: Settings) -> list[str]:
    """Add columns introduced after a table's first release to an older registry."""
    done = []
    for table in ADDED_COLUMNS:
        rows = spark.sql(f"DESCRIBE TABLE {settings.registry}.{table}").collect()
        existing = {r["col_name"] for r in rows if r["col_name"] and not r["col_name"].startswith("#")}
        for stmt in add_column_statements(settings.catalog, settings.registry_schema, table,
                                          existing):
            spark.sql(stmt)
            done.append(stmt)
    return done


def _require_ownable(w, flag: str, full_name: str) -> None:
    """Refuse to stamp ownership on a schema this accelerator did not create."""
    props = schema_properties(w, full_name)  # one read per schema
    if props is not None and props.get(MANAGED_PROPERTY) != MANAGED_VALUE:
        raise ValueError(
            f"schema {full_name} already exists and was not created by this accelerator; "
            f"choose another schema with --var {flag}=<name>"
        )


def run_setup(
    spark,
    w,
    settings: Settings,
    app_principal: str | None,
    warehouse_id: str | None = None,
) -> str | None:
    """Run the setup DDL; when *warehouse_id* is set also create/update the Genie space.

    Returns the Genie space id, or ``None`` when no warehouse was given.
    """
    _require_ownable(w, "registry_schema", settings.registry)
    _require_ownable(w, "samples_schema", settings.samples)
    create_packs = evidence_packs_missing(spark, settings)
    migrated = False
    for stmt in setup_statements(settings, app_principal, create_packs):
        # Columns added since a table's first release must exist before a view uses them
        # (an upgraded registry has the old table): migrate right before the first view.
        if not migrated and stmt.startswith("CREATE OR REPLACE VIEW"):
            migrate_columns(spark, settings)
            migrated = True
        spark.sql(stmt)
    if not migrated:
        migrate_columns(spark, settings)
    if not warehouse_id:
        return None
    recorded = recorded_genie_space_id(w, settings.registry)
    space_id = upsert_space(w, settings, warehouse_id, app_principal, recorded)
    if space_id != recorded:
        if not GENIE_SPACE_ID.fullmatch(space_id):
            raise ValueError(f"unexpected Genie space id: {space_id!r}")
        spark.sql(
            f"ALTER SCHEMA {settings.registry} SET DBPROPERTIES "
            f"('{GENIE_SPACE_PROPERTY}' = '{space_id}')"
        )
    return space_id

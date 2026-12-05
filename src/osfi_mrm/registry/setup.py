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
from osfi_mrm.registry.schema import ADDED_COLUMNS, add_column_statements, registry_ddl


def setup_statements(settings: Settings, app_principal: str | None) -> list[str]:
    c, r = settings.catalog, settings.registry_schema
    # The ownership marker is part of CREATE, so a schema this run creates is never left
    # unmarked; an existing schema is not re-stamped (IF NOT EXISTS), and run_setup has
    # already refused one that exists without the marker.
    marker = f"WITH DBPROPERTIES ('{MANAGED_PROPERTY}' = '{MANAGED_VALUE}')"
    stmts = [
        f"CREATE SCHEMA IF NOT EXISTS {settings.registry} {marker}",
        f"CREATE SCHEMA IF NOT EXISTS {settings.samples} {marker}",
        *registry_ddl(c, r),
        *framework_ddl(c, r),
        scorecard_view_ddl(c, r),
        signoff_status_view_ddl(c, r),
        model_facts_view_ddl(c, r),
        metrics_view_ddl(c, r),
        prevalidation_latest_view_ddl(c, r),
        control_status_view_ddl(c, r),
        framework_status_view_ddl(c, r),
        *assistant_function_ddl(c, r),
        *comment_statements(c, r),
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
        ]
    return stmts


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
    migrated = False
    for stmt in setup_statements(settings, app_principal):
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

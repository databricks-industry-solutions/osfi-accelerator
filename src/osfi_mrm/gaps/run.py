"""The single gap-analysis implementation (used by the refresh job and manage_scope)."""

from __future__ import annotations

from datetime import UTC, datetime

from osfi_mrm.config import Settings
from osfi_mrm.gaps.rules import analyze_model
from osfi_mrm.rules.pack import RulePack, catalog_rows, default_packs, evidence_record


def _by_key(rows: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(r["model_key"], []).append(r)
    return grouped


def assess(
    inventory: list[dict],
    edges: list[dict],
    snapshots: list[dict],
    signoffs: list[dict] | None = None,
    packs: tuple[RulePack, ...] | None = None,
) -> tuple[list[dict], list[str]]:
    """Return (findings, analyzed model_keys) for the given registry evidence."""
    edges_by, snaps_by = _by_key(edges), _by_key(snapshots)
    signs_by = _by_key(signoffs or [])
    now = datetime.now(UTC)
    findings: list[dict] = []
    for inv in inventory:
        k = inv["model_key"]
        findings.extend(analyze_model(inv, edges_by.get(k, []), snaps_by.get(k, []),
                                      signs_by.get(k, []), packs=packs, now=now))
    return findings, [inv["model_key"] for inv in inventory]


def evidence_records(inventory: list[dict], edges: list[dict], snapshots: list[dict],
                     signoffs: list[dict] | None = None) -> list[dict]:
    """One evidence record per model (what a rule sees), e.g. to dry-run a rule candidate."""
    edges_by, snaps_by, signs_by = _by_key(edges), _by_key(snapshots), _by_key(signoffs or [])
    return [evidence_record(inv, edges_by.get(inv["model_key"], []),
                            snaps_by.get(inv["model_key"], []),
                            signs_by.get(inv["model_key"], []))
            for inv in inventory]


def _table_rows(spark, settings: Settings, table: str, optional: bool = False) -> list[dict]:
    name = settings.table(table)
    if optional and not spark.catalog.tableExists(name):
        # Registries installed before this table existed: re-run setup to create it.
        print(f"WARNING: {name} does not exist; re-run setup to create it")
        return []
    return [r.asDict() for r in spark.table(name).collect()]


def load_evidence(spark, settings: Settings) -> tuple[list, list, list, list]:
    """(inventory, edges, snapshots, signoffs) rows from the registry."""
    return (_table_rows(spark, settings, "model_inventory"),
            _table_rows(spark, settings, "lineage_edges"),
            _table_rows(spark, settings, "monitoring_snapshots"),
            _table_rows(spark, settings, "signoff_decisions", optional=True))


def run_gap_analysis(spark, settings: Settings) -> int:
    """Analyze every model in the registry and write findings and the rule catalog."""
    from osfi_mrm.harvest.write import write_gap_findings, write_rule_catalog, write_tier_policy
    from osfi_mrm.rules.pack import tier_policy_rows

    packs = default_packs()
    analyzed_at = datetime.now(UTC).isoformat()
    findings, keys = assess(*load_evidence(spark, settings), packs)
    # delete_keys = every analyzed model, so a model that closed all its gaps loses stale rows.
    write_gap_findings(
        spark, settings.catalog, settings.registry_schema, findings,
        analyzed_at=analyzed_at, delete_keys=keys,
    )
    write_rule_catalog(spark, settings.catalog, settings.registry_schema, catalog_rows(packs),
                       loaded_at=analyzed_at)
    write_tier_policy(spark, settings.catalog, settings.registry_schema, tier_policy_rows(packs),
                      loaded_at=analyzed_at)
    snapshot_history(spark, settings)
    return len(findings)


def snapshot_history(spark, settings: Settings) -> None:
    """Append this run's findings and scorecard to the history tables (append only).

    Gives point-in-time and trend reporting (E-23 1.2) beyond Delta time-travel retention.
    Registries created before the history tables existed skip it until setup is re-run.
    """
    from osfi_mrm.registry.ops import history_statements

    if not spark.catalog.tableExists(settings.table("findings_history")):
        print("WARNING: history tables missing; re-run setup to create them")
        return
    for stmt in history_statements(settings.catalog, settings.registry_schema):
        spark.sql(stmt)

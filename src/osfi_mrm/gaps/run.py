"""The single gap-analysis implementation (used by the refresh job and manage_scope)."""

from __future__ import annotations

from datetime import UTC, datetime

from osfi_mrm.config import Settings
from osfi_mrm.gaps.rules import analyze_model


def _by_key(rows: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(r["model_key"], []).append(r)
    return grouped


def assess(
    inventory: list[dict], edges: list[dict], snapshots: list[dict]
) -> tuple[list[dict], list[str]]:
    """Return (findings, analyzed model_keys) for the given registry evidence."""
    edges_by, snaps_by = _by_key(edges), _by_key(snapshots)
    findings: list[dict] = []
    for inv in inventory:
        k = inv["model_key"]
        findings.extend(analyze_model(inv, edges_by.get(k, []), snaps_by.get(k, [])))
    return findings, [inv["model_key"] for inv in inventory]


def run_gap_analysis(spark, settings: Settings) -> int:
    """Analyze every model in the registry and write findings idempotently."""
    from osfi_mrm.harvest.write import write_gap_findings

    def rows(table: str) -> list[dict]:
        return [r.asDict() for r in spark.table(settings.table(table)).collect()]

    findings, keys = assess(
        rows("model_inventory"), rows("lineage_edges"), rows("monitoring_snapshots")
    )
    # delete_keys = every analyzed model, so a model that closed all its gaps loses stale rows.
    write_gap_findings(
        spark, settings.catalog, settings.registry_schema, findings,
        analyzed_at=datetime.now(UTC).isoformat(), delete_keys=keys,
    )
    return len(findings)

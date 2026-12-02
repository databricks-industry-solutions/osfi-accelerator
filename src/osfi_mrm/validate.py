"""Registry invariants checked after install and in CI (no demo-specific assertions,
except archetype presence when the bundled samples were harvested)."""

from __future__ import annotations

from dataclasses import dataclass

from osfi_mrm.rules.pack import SEVERITIES as _SEVERITIES
from osfi_mrm.rules.pack import all_dimensions

# Valid gap dimensions are whatever the shipped rule packs declare (active or proposed).
DIMENSIONS = frozenset(all_dimensions())
SEVERITIES = set(_SEVERITIES)
REQUIRED = ("model_key", "catalog", "schema", "use_case", "harvested_at")


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str = ""


def _refs(rows, keys):
    bad = sorted({r["model_key"] for r in rows} - keys)
    return not bad, f"unknown keys: {bad}" if bad else ""


def check_registry(inventory, edges, snapshots, findings, scorecard_count: int,
                   samples: tuple[str, str] | None) -> list[Check]:
    keys = [r["model_key"] for r in inventory]
    key_set = set(keys)
    dupes = sorted({k for k in keys if keys.count(k) > 1})
    missing = sorted({r.get("model_key") for r in inventory
                      if any(r.get(f) in (None, "") for f in REQUIRED)})
    bad_findings = [f for f in findings
                    if f["dimension"] not in DIMENSIONS or f["severity"] not in SEVERITIES]
    checks = [
        Check("inventory: unique model_key", not dupes, f"duplicates: {dupes}" if dupes else ""),
        Check("inventory: required fields", not missing,
              f"incomplete rows: {missing}" if missing else ""),
        Check("findings: reference inventory", *_refs(findings, key_set)),
        Check("findings: valid dimension and severity", not bad_findings,
              f"{len(bad_findings)} invalid" if bad_findings else ""),
        Check("lineage: reference inventory", *_refs(edges, key_set)),
        Check("monitoring: reference inventory", *_refs(snapshots, key_set)),
        Check("scorecard: one row per model", scorecard_count == len(inventory),
              f"scorecard={scorecard_count} inventory={len(inventory)}"),
    ]
    if samples is not None:
        rows = [r for r in inventory if (r["catalog"], r["schema"]) == samples]
        if rows:
            sample_keys = {r["model_key"] for r in rows}
            checks += [
                Check("samples: registered and served model",
                      any(r["registration_status"] == "registered" and r.get("endpoint_name")
                          for r in rows)),
                Check("samples: experiment-only model",
                      any(r["registration_status"] == "unregistered" for r in rows)),
                Check("samples: model-of-models asserted edge",
                      any(e["model_key"] in sample_keys and e["edge_type"] == "model"
                          and e["provenance"] == "asserted" for e in edges)),
                Check("samples: agent model", any(r.get("model_type") == "agent" for r in rows)),
            ]
    return checks


def failures(checks: list[Check]) -> list[Check]:
    return [c for c in checks if not c.ok]

"""Gap analysis for one model, driven by the rule packs.

``analyze_model`` evaluates a model's inventory record, lineage edges, monitoring snapshots and
sign-off decisions against the active rules of every shipped pack (``osfi_mrm/rules/packs``) and
returns the gap findings. The E-23 rules that used to live here as code are now the
``osfi_e23`` pack; the behaviour is unchanged (see ``tests/unit/osfi_mrm/test_rule_parity.py``).
"""

from __future__ import annotations

import datetime as _dt

from osfi_mrm.rules.pack import RulePack, evaluate_packs, evidence_record


def analyze_model(
    inventory: dict,
    edges: list[dict],
    snapshots: list[dict],
    signoffs: list[dict] | None = None,
    *,
    packs: tuple[RulePack, ...] | None = None,
    now: _dt.datetime | None = None,
) -> list[dict]:
    """Evaluate one model's evidence posture and return gap findings.

    Each finding has ``model_key``, ``dimension``, ``severity``, ``message``, ``detail``,
    ``rule_id``, ``guideline`` and ``requirement``. Returns ``[]`` when all evidence is present.
    """
    record = evidence_record(inventory, edges, snapshots, signoffs)
    return evaluate_packs(record, packs, now)

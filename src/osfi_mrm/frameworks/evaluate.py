"""Score a framework map (usually agent-drafted) against a reviewed reference map.

Used as the parse agent's evaluation: the reviewed OSFI E-23 map is the reference, and a change
to the prompt, the catalog descriptions or the model should not lower these numbers.

* requirement recall / precision: do the two maps find the same units (by id)?
* control recall / precision: over requirements both maps share, micro-averaged;
* automated recall: the same, counting only controls with a gap rule. A missed automated control
  changes a model's status (``gap`` vs ``manual``), so this is the number to watch.
"""

from __future__ import annotations


def _ratio(num: int, den: int) -> float:
    return num / den if den else 1.0


def score_map(reference: dict, candidate: dict, automated: set[str]) -> dict:
    ref = {r["id"]: set(r["controls"]) for r in reference["requirements"]}
    cand = {r["id"]: set(r["controls"]) for r in candidate["requirements"]}
    shared = sorted(set(ref) & set(cand))
    tp = sum(len(ref[i] & cand[i]) for i in shared)
    fp = sum(len(cand[i] - ref[i]) for i in shared)
    fn = sum(len(ref[i] - cand[i]) for i in shared)
    a_tp = sum(len(ref[i] & cand[i] & automated) for i in shared)
    a_fn = sum(len((ref[i] - cand[i]) & automated) for i in shared)
    return {
        "requirement_recall": _ratio(len(shared), len(ref)),
        "requirement_precision": _ratio(len(shared), len(cand)),
        "control_recall": _ratio(tp, tp + fn),
        "control_precision": _ratio(tp, tp + fp),
        "automated_recall": _ratio(a_tp, a_tp + a_fn),
        "missing_requirements": sorted(set(ref) - set(cand)),
        "extra_requirements": sorted(set(cand) - set(ref)),
        "missed_controls": {i: sorted(ref[i] - cand[i]) for i in shared if ref[i] - cand[i]},
        "extra_controls": {i: sorted(cand[i] - ref[i]) for i in shared if cand[i] - ref[i]},
    }

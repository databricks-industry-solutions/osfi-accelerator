"""The osfi_e23 pack reproduces the hand-coded E-23 rules it replaced, exactly.

``legacy_analyze_model`` is the previous ``osfi_mrm.gaps.rules.analyze_model`` verbatim; the
test sweeps every combination of the fields the rules read and compares the findings.
"""

from __future__ import annotations

import itertools

from osfi_mrm.gaps.rules import analyze_model


def legacy_analyze_model(
    inventory: dict,
    edges: list[dict],
    snapshots: list[dict],
) -> list[dict]:
    """Evaluate one model's evidence posture and return gap findings.

    Parameters
    ----------
    inventory:
        A single row from ``model_inventory`` (keys match the DDL columns plus
        ``registration_status``).
    edges:
        Rows from ``lineage_edges`` for this model.
    snapshots:
        Rows from ``monitoring_snapshots`` for this model.

    Returns
    -------
    list[dict]
        Zero or more finding dicts, each with exactly the keys:
        ``model_key``, ``dimension``, ``severity``, ``message``, ``detail``.
        Returns ``[]`` when all evidence is present.
    """
    findings: list[dict] = []
    model_key: str = inventory["model_key"]

    def _finding(dimension: str, severity: str, message: str, detail: str) -> dict:
        return {
            "model_key": model_key,
            "dimension": dimension,
            "severity": severity,
            "message": message,
            "detail": detail,
        }

    registered_model_name = inventory.get("registered_model_name")
    champion_version = inventory.get("champion_version")
    owner = inventory.get("owner")
    model_type = inventory.get("model_type")
    endpoint_name = inventory.get("endpoint_name")
    registration_status = inventory.get("registration_status")

    # --- registration ---------------------------------------------------------
    if registered_model_name is None:
        severity = "info" if registration_status == "unregistered" else "warn"
        findings.append(_finding(
            "registration",
            severity,
            "Model is not registered in Unity Catalog.",
            f"registration_status={registration_status!r}; registered_model_name is None.",
        ))

    # --- champion_alias -------------------------------------------------------
    # Only applicable when the model IS registered; skip when unregistered.
    if registered_model_name is not None and champion_version is None:
        findings.append(_finding(
            "champion_alias",
            "warn",
            "Registered model has no champion version alias.",
            f"registered_model_name={registered_model_name!r}; champion_version is None.",
        ))

    # --- ownership ------------------------------------------------------------
    if owner is None:
        findings.append(_finding(
            "ownership",
            "info",
            "Model has no declared owner.",
            "owner field is None in model_inventory.",
        ))

    # --- model_type -----------------------------------------------------------
    if model_type is None:
        findings.append(_finding(
            "model_type",
            "info",
            "Model type is not specified.",
            "model_type field is None in model_inventory.",
        ))

    # --- data_lineage ---------------------------------------------------------
    has_data_edge = any(e.get("edge_type") == "data" for e in edges)
    if not has_data_edge:
        findings.append(_finding(
            "data_lineage",
            "warn",
            "No data lineage edge recorded for this model.",
            "No edge with edge_type='data' found in lineage_edges.",
        ))

    # --- monitoring -----------------------------------------------------------
    if not snapshots:
        if endpoint_name:
            severity = "high"
            detail = (
                f"Model is deployed to endpoint {endpoint_name!r} but has no monitoring snapshots."
            )
        elif registered_model_name is not None:
            severity = "warn"
            detail = "Model is registered but has no monitoring snapshots."
        else:
            severity = "info"
            detail = "Model has no monitoring snapshots."
        findings.append(_finding(
            "monitoring",
            severity,
            "No monitoring snapshots found.",
            detail,
        ))

    # --- eval_evidence --------------------------------------------------------
    if model_type == "agent":
        has_genai_eval = any(s.get("source") == "genai_eval" for s in snapshots)
        if not has_genai_eval:
            findings.append(_finding(
                "eval_evidence",
                "high",
                "Agent model lacks GenAI evaluation evidence.",
                "model_type='agent' but no snapshot with source='genai_eval' found.",
            ))

    return findings


FIELDS = {
    "registered_model_name": [None, "c.s.m"],
    "registration_status": ["registered", "unregistered"],
    "champion_version": [None, "1"],
    "owner": [None, "o"],
    "model_type": [None, "classifier", "agent"],
    "endpoint_name": [None, "", "ep"],
}
EDGES = [[], [{"edge_type": "model", "target": "x"}], [{"edge_type": "data", "target": "t"}]]
SNAPS = [[], [{"source": "monitor_profile"}], [{"source": "genai_eval"}]]


def _strip(findings):
    return [(f["model_key"], f["dimension"], f["severity"], f["message"], f["detail"])
            for f in findings]


def test_pack_matches_legacy_rules_on_every_combination():
    n = 0
    for values in itertools.product(*FIELDS.values()):
        inv = {"model_key": "c.s.m", **dict(zip(FIELDS, values, strict=True))}
        for edges, snaps in itertools.product(EDGES, SNAPS):
            assert _strip(analyze_model(inv, edges, snaps)) == _strip(
                legacy_analyze_model(inv, edges, snaps)), (inv, edges, snaps)
            n += 1
    assert n == 2 * 2 * 2 * 2 * 3 * 3 * 3 * 3

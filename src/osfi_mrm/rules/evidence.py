"""The evidence vocabulary: the fields a rule may test.

This is the contract shared by every rule pack, by human rule authors, and by the agent that
proposes rule candidates. It is guideline-agnostic: an E-23 rule, an SR 26-2 rule and a PRA SS1/23
rule all read the same harvested evidence. To make a new kind of requirement checkable, add a
harvester that writes the evidence, then add the field here; every pack can then use it.

A rule sees one *evidence record* per model:

* the model's ``model_inventory`` row (top-level fields, plus ``details.<key>``), and
* three collections: ``edges`` (``lineage_edges``), ``snapshots`` (``monitoring_snapshots``)
  and ``signoffs`` (``signoff_decisions``), each filtered to the model, and
* ``approval_state``, derived from ``signoffs`` by :func:`approval_state`.
"""

from __future__ import annotations

INVENTORY_FIELDS: dict[str, str] = {
    "model_key": "Registry identifier of the model",
    "catalog": "Unity Catalog catalog of the model",
    "schema": "Unity Catalog schema of the model",
    "use_case": "Business use case (mrm_use_case tag, else the model name)",
    "registered_model_name": "Unity Catalog full name; null when the model is not registered",
    "model_version": "Model version harvested",
    "champion_version": "Version behind the champion alias; null when there is no alias",
    "model_type": "Algorithmic family, e.g. classifier, glm, simulation, agent",
    "owner": "Model owner (Unity Catalog owner or mrm_owner tag)",
    "experiment_id": "MLflow experiment backing the model",
    "run_id": "MLflow run backing the model",
    "endpoint_name": "The model's own serving endpoint; null when not served",
    "inference_table": "AI Gateway inference table of that endpoint",
    "monitor_tables": "List of monitored tables attributed to the model",
    "uc_functions": "List of Unity Catalog functions the model depends on",
    "registration_status": "'registered' or 'unregistered'",
    "details.risk_tier": "Model risk rating (mrm_risk_tier tag)",
    "details.upstream_models": "List of upstream models declared for the model",
    "details.materiality": "Model materiality (mrm_materiality or model_materiality tag)",
    "details.complexity": "Model complexity (mrm_complexity or model_complexity tag)",
    "details.review_status": "Review status, e.g. REQUESTED (mrm_review_status or model_review)",
    "details.developer": "Model developer: mrm_developer tag, else the version or run creator",
    "details.origin": "Model origin: internal, vendor, open_source, third_party_data (mrm_model_origin)",
    "details.deployed_at": "Date deployed into production (mrm_deployed_on, else endpoint config time)",
    "details.status": "Lifecycle status: active or decommissioned (mrm_status tag)",
    "details.retain_until": "Retention date for a decommissioned model (mrm_retain_until tag)",
    "details.fallback": "Contingency for unavailability or failure (mrm_fallback tag)",
    "details.alert_count": "Databricks SQL alerts watching the model (its tables or name)",
    "details.breached_alerts": "Names of those alerts whose last evaluation is TRIGGERED",
    "details.deployment_job_id": "MLflow 3 deployment job governing the model (change control)",
    "details.has_deployment_job": "True when the registered model has an MLflow 3 deployment job",
    "details.deployment_state": "Last deployment-job run state of the version: succeeded, failed, running, pending",
    "details.data_fingerprint": "Hash of the lineage data tables' schemas (a change is a review trigger)",
    "details.missing_documentation": "Documentation elements the tier requires that are absent",
    "details.guardrails": "Served: AI Gateway guardrails (safety, PII, keywords or topics) are on",
    "details.pii_guardrail": "Served: an AI Gateway PII guardrail is on",
    "details.rate_limited": "Served: AI Gateway rate limits are set",
    "details.inference_logging": "Served: the AI Gateway inference table is enabled",
    "details.broad_access": "Served: all workspace or account users can query the endpoint",
    "details.external_provider": "Served: the external model provider behind the endpoint",
    "details.output_tables": "Tables the model writes its outputs to (mrm_output_tables tag)",
    "details.decommissioned_on": "Date the model was decommissioned (mrm_decommissioned_on)",
    # Derived from ``signoffs`` (sign-off data contract 0.3, 3.4), the same rule as signoff_status.
    "approval_state": ("Latest approver row for model_version (by decided_at, then decision_id):"
                       " 'pending' (none), 'approved' (approve), 'conditional' (condition) or"
                       " 'rejected' (reject, or any other value including exempt, remediate,"
                       " unknown or null)"),
}

COLLECTIONS: dict[str, dict[str, str]] = {
    "edges": {
        "edge_type": "'data' (input table) or 'model' (upstream model, endpoint or function)",
        "target": "The table, model, endpoint or function",
        "provenance": "'native' (logged by MLflow) or 'asserted' (declared by tag or resources)",
        "context": "e.g. training_input, upstream_model, serving_endpoint, uc_function",
    },
    "snapshots": {
        "source": "'monitor_profile', 'monitor_drift' or 'genai_eval'",
        "metric_name": "Metric name, e.g. profile_metrics_rows",
        "metric_value": "Metric value (number)",
        "window_start": "Start of the metric window",
        "window_end": "End of the metric window",
    },
    "signoffs": {
        "model_version": "Model version the decision applies to",
        "decision_id": "Unique id of the decision (the tie-break after decided_at)",
        "role": "'owner', 'reviewer' or 'approver' (E-23 model stakeholder roles)",
        "decision": "'approve', 'condition' or 'reject'",
        "decided_by": "Identity that recorded the decision",
        "decided_at": "Time of the decision",
        "risk_rating": "Risk rating affirmed by the decision",
        "conditions": "List of conditions or compensating mitigants",
        "approved_uses": "List of approved uses",
        "limitations": "List of known limitations",
        "next_review_date": "Date the next model review is due",
    },
}


def describe() -> str:
    """Plain-text listing of the vocabulary, for prompts and docs."""
    lines = ["Model fields (top level):"]
    lines += [f"  {k}: {v}" for k, v in INVENTORY_FIELDS.items()]
    for name, fields in COLLECTIONS.items():
        lines.append(f"Collection '{name}' (use with count):")
        lines += [f"  {k}: {v}" for k, v in fields.items()]
    return "\n".join(lines)


def record_field_ok(path: str) -> bool:
    return path in INVENTORY_FIELDS


def item_field_ok(collection: str, path: str) -> bool:
    return path in COLLECTIONS.get(collection, {})


_APPROVAL_STATES = {"approve": "approved", "condition": "conditional"}


def _latest_key(row: dict):
    # decided_at DESC with NULLs last, then decision_id DESC, as in the signoff_status view.
    at = row.get("decided_at")
    return (0, "", str(row.get("decision_id") or "")) if at is None else (
        1, at, str(row.get("decision_id") or ""))


def approval_state(signoffs: list[dict], model_version) -> str:
    """The sign-off state of *model_version* from its latest approver row (contract 0.3, 3.4).

    ``pending`` with no approver row; ``approved`` / ``conditional`` for ``approve`` /
    ``condition``; ``rejected`` for anything else, so an unknown decision fails closed. Stale and
    the review triggers are the view's (``signoff_status``); rules see only the decision.
    """
    version = model_version or None
    rows = [s for s in signoffs
            if s.get("role") == "approver" and (s.get("model_version") or None) == version]
    if not rows:
        return "pending"
    try:
        latest = max(rows, key=_latest_key)
    except TypeError:  # mixed decided_at types: compare as text (ISO timestamps sort correctly)
        latest = max(rows, key=lambda r: tuple(str(x) for x in _latest_key(r)))
    return _APPROVAL_STATES.get(latest.get("decision"), "rejected")

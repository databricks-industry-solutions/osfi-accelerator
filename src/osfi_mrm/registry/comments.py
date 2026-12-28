"""UC COMMENTs on the registry — Genie grounds on these."""

from __future__ import annotations


def comment_statements(catalog: str, registry_schema: str) -> list[str]:
    r = f"{catalog}.{registry_schema}"
    return [
        (f"COMMENT ON SCHEMA {r} IS 'Model Risk Management registry: read-only aggregation of"
        " model governance evidence harvested from native MLflow/Unity Catalog assets, held per"
        " universal control and reported against each loaded framework (OSFI E-23 and any"
        " other regulation or policy).'"),
        (f"COMMENT ON TABLE {r}.model_inventory IS 'One row per governed model: identity, type,"
        " registration, serving endpoint, and pointers to its evidence.'"),
        (f"COMMENT ON TABLE {r}.evaluation_runs IS 'Append-only performance evaluation history"
         " for MLflow ML, custom LLM and model-service revisions: actual MLflow run, dataset"
         " reference/digest, metrics, thresholds, artifacts, outcome and actor. A passing"
         " evaluation does not grant approval. Separate from framework pre-validation.'"),
        (f"COMMENT ON TABLE {r}.gap_findings IS 'Evidence gaps per model raised by the rule"
        " packs (dimension, severity info/warn/high, rule_id, guideline, requirement).'"),
        # COMMENT ON VIEW is not supported on all runtimes; COMMENT ON TABLE works for views.
        (f"COMMENT ON TABLE {r}.mrm_scorecard IS 'MRM scorecard: each model with its gap count,"
        " worst severity, and gap dimensions — the primary Genie query surface.'"),
        (f"COMMENT ON TABLE {r}.harvest_scopes IS 'Config: extra discovery scopes (catalog or"
        " catalog.schema) added at runtime via manage_scope; the bundle discovery_scopes"
        " variable is always included.'"),
        (f"ALTER TABLE {r}.model_inventory ALTER COLUMN model_key COMMENT 'Unique model"
        " identifier shared across all registry tables: the UC model full name"
        " (catalog.schema.model) or catalog.schema.exp:<experiment>@<experiment_id> for"
        " experiment-only models.'"),
        (f"ALTER TABLE {r}.model_inventory ALTER COLUMN model_type COMMENT 'Algorithmic family"
        " (e.g. classifier, regressor, glm, simulation, agent).'"),
        (f"ALTER TABLE {r}.model_inventory ALTER COLUMN registration_status COMMENT 'registered"
        " (in the UC model registry) or unregistered (experiment-only).'"),
        (f"ALTER TABLE {r}.model_inventory ALTER COLUMN endpoint_name COMMENT 'Serving endpoint"
        " name if the model is deployed; null otherwise.'"),
        (f"ALTER TABLE {r}.gap_findings ALTER COLUMN dimension COMMENT 'Evidence dimension"
        " (from the rule pack): registration, champion_alias, ownership, model_type,"
        " data_lineage, monitoring, eval_evidence, approval.'"),
        (f"COMMENT ON TABLE {r}.rule_catalog IS 'Deterministic evidence rules from the rule"
        " packs (one row per rule): guideline, requirement, dimension, severities, status"
        " active or proposed, and controls (the universal control ids the rule evidences, which"
        " is how one rule serves every framework).'"),
        (f"COMMENT ON TABLE {r}.controls IS 'Universal MRM control catalog (regulation-neutral)."
        " A control is automated when an active rule names it (rule_catalog.controls); otherwise"
        " a person attests it per model in control_attestations.'"),
        (f"COMMENT ON TABLE {r}.framework_requirements IS 'Requirements of each loaded framework"
        " (regulation or internal policy; framework_id is the guideline key) with a verbatim"
        " quote, its page, and the control ids it maps to. review is draft (agent-generated,"
        " unreviewed) or approved (with reviewed_by and reviewed_at).'"),
        (f"COMMENT ON TABLE {r}.control_attestations IS 'Attestations of documentary controls per"
        " model (optionally per version): status met, not_met or not_applicable, with an evidence"
        " link and who attested. Append only; the latest unexpired row per model and control"
        " counts, for every framework. The MRM app writes it with its service principal;"
        " attested_by is the caller from the app proxy header (identity_source"
        " app_proxy_header).'"),
        (f"COMMENT ON TABLE {r}.control_status IS 'Per model and universal control: state gap,"
        " evidenced or pending (documentary, not yet attested), with the rules that check it,"
        " the rules that failed, and the attestation behind it.'"),
        (f"COMMENT ON TABLE {r}.framework_status IS 'Per model and framework requirement: status"
        " gap, pending, evidenced or unmapped, rolled up from the controls the requirement maps"
        " to, with failing and pending controls. Use it to compare frameworks side by side.'"),
        (f"COMMENT ON TABLE {r}.control_status_history IS 'Snapshot of control_status at each"
        " framework load (snapshot_at), for questions about the status on a past date.'"),
        (f"COMMENT ON TABLE {r}.rule_candidates IS 'Rules proposed by the guideline agent from"
        " a regulation section, with validation errors and dry-run hits; a person accepts or"
        " rejects each one before it enters a rule pack.'"),
        (f"COMMENT ON TABLE {r}.signoff_decisions IS 'Model sign-off decisions (E-23 3.4), sign-off"
        " data contract 0.3: one row per decision; role reviewer, approver, security or"
        " committee; decision approve, condition or reject (plus exempt and remediate)."
        " evidence_hash binds a decision to the evidence pack it covered; source_system names the"
        " writer. Append only. The MRM app writes it with its service principal; decided_by is"
        " the caller from the app proxy header (identity_source app_proxy_header).'"),
        (f"COMMENT ON TABLE {r}.signoff_submissions IS 'Review requests (sign-off data contract"
        " 0.3, process step 1 Submit): one row per request by the model owner or developer for a"
        " registered version. Written by the MRM app with its service principal; submitted_by is"
        " the caller from the app proxy header (identity_source app_proxy_header). Append only."
        " A decision takes submitted_by from the latest row for its exact version.'"),
        (f"COMMENT ON TABLE {r}.signoff_conditions IS 'Conditions of an approver condition"
        " decision (sign-off data contract 0.3): one row per condition with an accountable owner"
        " and a due date. Append only: marking it met appends a row to signoff_conditions_met"
        " (met_* here holds only values written in place by earlier versions). Overdue when"
        " unmet after due_date.'"),
        (f"COMMENT ON TABLE {r}.signoff_conditions_met IS 'Mark-met events of"
        " signoff_conditions: one row per request, keyed by met_op_id, written by the MRM app with"
        " its service principal; met_by is the verified caller. The first valid event per"
        " condition_id (met_at, met_by and met_op_id set; by met_at, then met_op_id) counts."
        " Append only.'"),
        (f"COMMENT ON TABLE {r}.retired_models IS 'Decommission record (E-23 3.6): the last"
        " inventory row, version history and declared dependencies of each model that left"
        " scope, archived before it was purged. Append only; never purged.'"),
        (f"COMMENT ON TABLE {r}.prevalidation_runs IS 'Agentic pre-validation runs: one row per"
        " model, version and guideline assessed, with status, verdict counts and summary. Advisory:"
        " not a validation or a compliance determination.'"),
        (f"COMMENT ON TABLE {r}.prevalidation_findings IS 'Requirement-level verdicts from the"
        " pre-validation agent (ready, strengthen, missing, over_indexed, deferred,"
        " not_applicable), each cited to guideline element_ids; cited=false means no valid"
        " citation survived grounding.'"),
        (f"COMMENT ON TABLE {r}.prevalidation_latest IS 'Findings of the latest successful"
        " pre-validation run per model, version and guideline.'"),
        (f"COMMENT ON TABLE {r}.signoff_status IS 'Sign-off state per model and version:"
        " pending, approved, conditional, rejected, stale, review_due or decommissioned, from the"
        " latest approver row (sign-off data contract 0.3). Any decision other than approve or"
        " condition, including exempt, remediate, an unknown value or NULL, is rejected.'"),
        (f"ALTER TABLE {r}.gap_findings ALTER COLUMN severity COMMENT 'Gap severity: info"
        " (advisory) < warn (attention needed) < high (must remediate).'"),
    ]

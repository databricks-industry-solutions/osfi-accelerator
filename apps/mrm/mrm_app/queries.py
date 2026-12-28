"""Every SQL statement the app runs, as constants.

Table references are always ``IDENTIFIER(:catalog || '.' || :schema || '.<table>')`` with named
parameters, or ``IDENTIFIER(:evidence_packs)`` for the configured evidence_packs source (a
validated three-part name from the app settings); nothing user-supplied is interpolated into SQL
text. tests/test_bundle_contract.py enforces this.

Writes (``INSERT_*`` and ``MARK_CONDITION_MET``) run with the app's service principal, so who
decided is a bound parameter (``:decided_by`` / ``:met_by`` / ``:attested_by``): the caller's proxy identity, checked
against ``current_user()`` on the caller's own token first (``signoff.verify_caller``). The
request body never supplies it.
"""

from __future__ import annotations


def _t(table: str) -> str:
    return f"IDENTIFIER(:catalog || '.' || :schema || '.{table}')"


SCORECARD = f"""
SELECT s.model_key, s.`schema`, s.use_case, s.model_type, s.registration_status,
       s.endpoint_name, i.details:risk_tier::string AS risk_tier,
       coalesce(i.details:status::string, 'active') AS status,
       i.details:materiality::string AS materiality, s.gap_count, s.max_severity, s.dimensions,
       i.owner, i.model_version, i.champion_version, i.harvested_at
FROM {_t('mrm_scorecard')} s
LEFT JOIN {_t('model_inventory')} i ON i.model_key = s.model_key
ORDER BY CASE s.max_severity WHEN 'high' THEN 0 WHEN 'warn' THEN 1 WHEN 'info' THEN 2 ELSE 3 END,
         s.gap_count DESC, s.model_key
LIMIT 5000
"""

RETIRED_MODELS = f"""
SELECT model_key, registered_model_name, model_version, model_type, owner, use_case, risk_tier,
       versions, lineage, last_harvested_at, retired_at, reason
FROM {_t('retired_models')}
ORDER BY retired_at DESC
LIMIT 500
"""

SIGNOFF_STATUS = f"""
SELECT model_key, model_version, signoff_state, decision, decided_by, decided_at,
       next_review_date, conditions, reviewer_decision, reviewer_decided_at, review_trigger,
       rating_status, confirmed_rating, evidence_hash, current_evidence_hash,
       open_conditions_overdue
FROM {_t('signoff_status')}
LIMIT 5000
"""

MODEL_INVENTORY = f"""
SELECT model_key, catalog, `schema`, use_case, registered_model_name, model_version,
       champion_version, model_type, owner, experiment_id, run_id, endpoint_name,
       inference_table, monitor_tables, uc_functions, registration_status, harvested_at,
       to_json(details) AS details
FROM {_t('model_inventory')}
WHERE model_key = :model_key
"""

MODEL_EVALUATIONS = f"""
SELECT evaluation_id, model_key, model_version, model_class, serving_target, model_owner,
       run_id, run_uri, dataset_uri, dataset_digest, metrics, artifacts, thresholds,
       outcome, evaluator, notes, recorded_at, recorded_by
FROM {_t('evaluation_runs')}
WHERE model_key = :model_key
ORDER BY recorded_at DESC
LIMIT 200
"""

MODEL_LINEAGE = f"""
SELECT edge_type, target, provenance, context, harvested_at
FROM {_t('lineage_edges')}
WHERE model_key = :model_key
ORDER BY edge_type, target
"""

MODEL_MONITORING = f"""
SELECT source, metric_name, metric_value, window_start, window_end, harvested_at
FROM {_t('monitoring_snapshots')}
WHERE model_key = :model_key
ORDER BY source, metric_name
"""

MODEL_CONSUMERS = f"""
SELECT consumer_type, consumer, via, events, last_seen, checked_at
FROM {_t('model_consumers')}
WHERE model_key = :model_key
ORDER BY last_seen DESC NULLS LAST, consumer_type, consumer
LIMIT 500
"""

MODEL_FINDINGS = f"""
SELECT severity, dimension, requirement, rule_id, guideline, message, detail, analyzed_at
FROM {_t('gap_findings')}
WHERE model_key = :model_key
ORDER BY CASE severity WHEN 'high' THEN 0 WHEN 'warn' THEN 1 ELSE 2 END, dimension
"""

MODEL_SIGNOFFS = f"""
SELECT decision_id, model_version, role, decision, decided_by, decided_at, rationale,
       conditions, approved_uses, limitations, risk_rating, residual_risk, justification,
       evidence_pack_uri, rule_pack_version, next_review_date, evidence_hash, evidence_format,
       submitted_by, identity_source, source_system
FROM {_t('signoff_decisions')}
WHERE model_key = :model_key
ORDER BY decided_at DESC, decision_id DESC
"""

MODEL_SIGNOFF_STATUS = f"""
SELECT model_version, signoff_state, decision, decided_by, decided_at, next_review_date,
       conditions, reviewer_decision, reviewer_decided_at, review_trigger, rating_status,
       confirmed_rating, evidence_hash, current_evidence_hash, open_conditions_overdue
FROM {_t('signoff_status')}
WHERE model_key = :model_key
"""

RULE_CATALOG = f"""
SELECT pack, pack_version, guideline, rule_id, dimension, requirement, requirement_title, title,
       status, severities, citation, source, loaded_at
FROM {_t('rule_catalog')}
ORDER BY guideline, requirement, rule_id
"""

RULE_FAILURES = f"""
SELECT rule_id, count(DISTINCT model_key) AS models_failing,
       max(CASE severity WHEN 'high' THEN 3 WHEN 'warn' THEN 2 WHEN 'info' THEN 1 ELSE 0 END)
         AS sev_rank
FROM {_t('gap_findings')}
WHERE rule_id IS NOT NULL
GROUP BY rule_id
"""

RULE_CANDIDATES = f"""
SELECT candidate_id, pack, guideline, section, element_ids, rule_id, rule_json, status,
       validation_errors, dry_run_hits, proposed_by, proposed_at, reviewed_by, reviewed_at
FROM {_t('rule_candidates')}
ORDER BY proposed_at DESC
LIMIT 500
"""

SIGNOFF_QUEUE = f"""
SELECT st.model_key, st.model_version, st.signoff_state, st.decision, st.decided_by,
       st.decided_at, st.next_review_date, st.conditions, st.reviewer_decision,
       st.reviewer_decided_at, st.review_trigger, st.rating_status, st.open_conditions_overdue,
       i.use_case, i.owner, i.model_type, i.endpoint_name,
       i.details:risk_tier::string AS risk_tier
FROM {_t('signoff_status')} st
LEFT JOIN {_t('model_inventory')} i ON i.model_key = st.model_key
ORDER BY CASE st.signoff_state WHEN 'review_due' THEN 0 WHEN 'stale' THEN 0 WHEN 'pending' THEN 1
              WHEN 'rejected' THEN 2 WHEN 'conditional' THEN 3 ELSE 4 END,
         st.model_key
LIMIT 5000
"""

# Fallback read of the Genie space id (the schema property written by the setup job), used only
# when the Unity Catalog schemas API is not reachable with the user's token scopes.
DESCRIBE_SCHEMA = "DESCRIBE SCHEMA EXTENDED IDENTIFIER(:catalog || '.' || :schema)"

MODEL_PREVALIDATION_RUNS = f"""
SELECT run_id, guideline, model_version, status, error, domains, verdict_counts, summary,
       endpoint, started_at, finished_at
FROM {_t('prevalidation_runs')}
WHERE model_key = :model_key
ORDER BY finished_at DESC
LIMIT 20
"""

MODEL_PREVALIDATION_FINDINGS = f"""
SELECT run_id, guideline, domain, section_id, section_title, anchor, requirement, stage, verdict,
       evidence, rationale, next_step, element_ids, cited
FROM {_t('prevalidation_latest')}
WHERE model_key = :model_key
ORDER BY guideline,
         CASE verdict WHEN 'missing' THEN 0 WHEN 'strengthen' THEN 1 WHEN 'over_indexed' THEN 2
                      WHEN 'ready' THEN 3 WHEN 'deferred' THEN 4 ELSE 5 END,
         domain, section_id
LIMIT 2000
"""


MODEL_DOCUMENTATION = f"""
SELECT model_key, model_version, model_description, version_description, run_description,
       model_tags, version_tags, versions, params, metrics, run_tags, notebook_path, artifacts,
       notebook, data_dependencies, errors, harvested_at
FROM {_t('model_documentation')}
WHERE model_key = :model_key
"""

# Submission evidence for an on-demand pre-validation (columns the agent reads).
MODEL_FINDINGS_FOR_AGENT = f"""
SELECT rule_id, requirement, severity, message
FROM {_t('gap_findings')}
WHERE model_key = :model_key
"""

# The guideline corpus is read from its tables (not through the get_guideline_* table functions)
# so every reference stays an IDENTIFIER() with bound parameters.
GUIDELINE_CATALOG = f"""
SELECT c.guideline, c.title, c.regulator, c.jurisdiction, c.published, c.effective, c.status,
       c.supersedes, c.source, c.loaded, c.updated_at,
       count(s.section_id) AS n_sections, sum(s.n_elements) AS n_elements
FROM {_t('guideline_catalog')} c
LEFT JOIN {_t('guideline_sections')} s
  ON s.guideline = c.guideline AND s.section_title IS NOT NULL
GROUP BY c.guideline, c.title, c.regulator, c.jurisdiction, c.published, c.effective, c.status,
         c.supersedes, c.source, c.loaded, c.updated_at
ORDER BY c.jurisdiction, CASE c.status WHEN 'current' THEN 0 ELSE 1 END, c.guideline
"""

GUIDELINE_TOC = f"""
SELECT section_id, section_title
FROM {_t('guideline_sections')}
WHERE guideline = :guideline AND section_title IS NOT NULL
ORDER BY section_id
"""

GUIDELINE_TEXT = f"""
SELECT s.section_id, g.element_id, g.content
FROM {_t('guideline_elements')} g
JOIN {_t('guideline_sections')} s
  ON g.guideline = s.guideline
 AND g.element_id BETWEEN s.first_element_id AND s.last_element_id
WHERE s.guideline = :guideline
  AND coalesce(g.element_type, '') NOT IN ('page_header', 'page_footer', 'page_number', 'figure')
  AND g.content IS NOT NULL AND g.content != ''
ORDER BY s.section_id, g.element_id
"""

# The E-23 guide finds a requirement's passage by a short phrase (bounded, bound as a parameter).
GUIDELINE_LOCATE = f"""
SELECT element_id, page_id
FROM {_t('guideline_elements')}
WHERE guideline = :guideline
  AND coalesce(element_type, '') NOT IN ('page_header', 'page_footer', 'page_number', 'figure')
  AND x1 IS NOT NULL
  AND lower(regexp_replace(content, '[\\n\\r\\t ]+', ' ')) LIKE concat('%', lower(:phrase), '%')
ORDER BY element_id
LIMIT 1
"""

GUIDELINE_ELEMENT = f"""
SELECT guideline, element_id, element_type, content, page_id, x1, y1, x2, y2, image_uri,
       source_sha256, source_locator
FROM {_t('guideline_elements')}
WHERE guideline = :guideline AND element_id = CAST(:element_id AS INT)
LIMIT 1
"""

# --- sign-off writes (see mrm_app.signoff) --------------------------------------------------
# current_user() on the caller's own token: the identity every check uses, and what the proxy
# header must match before the app's service principal writes.
WHOAMI = "SELECT current_user() AS user"

# Approval authority by risk tier (E-23 2.3), checked natively as the signed-in user.
IS_GROUP_MEMBER = "SELECT is_account_group_member(:group_name) AS member"

TIER_POLICY = f"""
SELECT *
FROM {_t('tier_policy')}
ORDER BY tier
"""

COVERAGE_GAPS = f"""
SELECT c.model_name, c.catalog, c.`schema`, c.owner, c.comment, c.reason, c.checked_at,
       (SELECT max_by(d.decided_by, d.decided_at) FROM {_t('signoff_decisions')} d
         WHERE d.model_key = c.model_name AND d.decision = 'exempt') AS exempted_by,
       (SELECT max(d.decided_at) FROM {_t('signoff_decisions')} d
         WHERE d.model_key = c.model_name AND d.decision = 'exempt') AS exempted_at,
       (SELECT max_by(d.rationale, d.decided_at) FROM {_t('signoff_decisions')} d
         WHERE d.model_key = c.model_name AND d.decision = 'exempt') AS exemption_rationale
FROM {_t('coverage_gaps')} c
ORDER BY c.reason, c.model_name
LIMIT 2000
"""

# --- risk appetite (E-23 1.2, 2.2) ---------------------------------------------------------
# A plan recorded since the current breach began, and not past its due date.
_plan_where = ("d.model_key = concat('appetite:', s.limit_id) AND d.decision = 'remediate' "
         "AND d.decided_at >= s.breached_since")
_REMEDIATED = (f"EXISTS (SELECT 1 FROM {_t('signoff_decisions')} d WHERE {_plan_where} "
               "AND (d.next_review_date IS NULL OR d.next_review_date >= current_date()))")

APPETITE_STATUS = f"""
SELECT s.appetite, s.appetite_version, s.limit_id, s.title, s.statement_ref, s.measure,
       s.operator, s.threshold, s.mode, s.actual, s.numerator, s.denominator, s.headroom,
       s.status, s.breached_since, s.evaluated_at, s.committee_group,
       (SELECT max_by(d.decided_by, d.decided_at) FROM {_t('signoff_decisions')} d
         WHERE {_plan_where})
         AS remediated_by,
       (SELECT max(d.decided_at) FROM {_t('signoff_decisions')} d
         WHERE {_plan_where})
         AS remediated_at,
       (SELECT max_by(d.rationale, d.decided_at) FROM {_t('signoff_decisions')} d
         WHERE {_plan_where})
         AS remediation_plan,
       (SELECT max_by(d.next_review_date, d.decided_at) FROM {_t('signoff_decisions')} d
         WHERE {_plan_where})
         AS remediation_due,
       s.status = 'breach' AND s.mode = 'block' AND NOT {_REMEDIATED} AS blocking
FROM {_t('appetite_status')} s
ORDER BY s.statement_ref
"""

APPETITE_HISTORY = f"""
SELECT limit_id, snapshot_at, actual, status
FROM {_t('appetite_history')}
QUALIFY row_number() OVER (PARTITION BY limit_id ORDER BY snapshot_at DESC) <= 90
ORDER BY limit_id, snapshot_at
"""

# Limits set to block that are breached, unremediated, and have this model in their scope.
APPETITE_BLOCKS = f"""
SELECT s.limit_id, s.title, s.statement_ref
FROM {_t('appetite_status')} s
JOIN {_t('appetite_scope')} sc ON sc.limit_id = s.limit_id
WHERE sc.model_key = :model_key AND s.mode = 'block' AND s.status = 'breach'
  AND NOT {_REMEDIATED}
"""

APPETITE_LIMIT = f"""
SELECT limit_id, title, status, breached_since, committee_group FROM {_t('appetite_status')}
WHERE limit_id = :limit_id
"""

INSERT_REMEDIATION = f"""
INSERT INTO {_t('signoff_decisions')}
  (decision_id, model_key, model_version, role, decision, decided_by, decided_at, rationale,
   next_review_date, identity_source, source_system)
SELECT :decision_id, concat('appetite:', :limit_id), NULL, 'committee', 'remediate',
       :decided_by, current_timestamp(), :plan, CAST(:due_date AS DATE),
       :identity_source, 'mrm_app'
"""

# --- board reporting (E-23 1.1, 1.2): the approved board pack is a committee decision -------
COMMITTEE_GROUP = f"""
SELECT max(committee_group) AS committee_group FROM {_t('appetite_status')}
"""

BOARD_REPORTS = f"""
SELECT substring(model_key, 14) AS period, decided_by, decided_at, rationale AS summary,
       evidence_pack_uri AS uri
FROM {_t('signoff_decisions')}
WHERE model_key LIKE 'board_report:%' AND decision = 'approve'
ORDER BY decided_at DESC
LIMIT 40
"""

INSERT_BOARD_REPORT = f"""
INSERT INTO {_t('signoff_decisions')}
  (decision_id, model_key, model_version, role, decision, decided_by, decided_at, rationale,
   evidence_pack_uri, identity_source, source_system)
SELECT :decision_id, concat('board_report:', :period), NULL, 'committee', 'approve',
       :decided_by, current_timestamp(), :summary, :uri, :identity_source, 'mrm_app'
"""

COVERAGE_ITEM = f"""
SELECT model_name, owner, reason
FROM {_t('coverage_gaps')}
WHERE model_name = :model_name
"""

# A negligible-risk exemption (E-23 2.2): an approver decision on a model that is not inventoried.
INSERT_EXEMPTION = f"""
INSERT INTO {_t('signoff_decisions')}
  (decision_id, model_key, model_version, role, decision, decided_by, decided_at, rationale,
   risk_rating, findings_snapshot, identity_source, source_system)
SELECT :decision_id, :model_name, NULL, 'approver', 'exempt', :decided_by,
       current_timestamp(), :rationale, 'negligible', :reason, :identity_source, 'mrm_app'
"""

RULE_PACK_VERSIONS = f"""
SELECT DISTINCT pack, pack_version
FROM {_t('rule_catalog')}
ORDER BY pack
"""

# decided_at comes from the warehouse; decided_by is the verified caller (see the module docstring).
INSERT_SIGNOFF = f"""
INSERT INTO {_t('signoff_decisions')}
  (decision_id, model_key, model_version, role, decision, decided_by, decided_at, rationale,
   conditions, approved_uses, limitations, risk_rating, evidence_pack_uri, findings_snapshot,
   rule_pack_version, next_review_date, residual_risk, justification, data_fingerprint,
   evidence_hash, evidence_format, submitted_by, identity_source, source_system)
SELECT :decision_id, :model_key, :model_version, :role, :decision, :decided_by,
       current_timestamp(), :rationale,
       from_json(:conditions, 'ARRAY<STRING>'), from_json(:approved_uses, 'ARRAY<STRING>'),
       from_json(:limitations, 'ARRAY<STRING>'), :risk_rating, :evidence_pack_uri,
       :findings_snapshot, :rule_pack_version, CAST(:next_review_date AS DATE),
       :residual_risk, :justification, :data_fingerprint,
       :evidence_hash, :evidence_format, :submitted_by, :identity_source, 'mrm_app'
"""

# --- sign-off data contract 0.3 (docs/signoff.md) ----------------------------------------------
# Process step 1 (Submit): the latest review request for one exact version. A decision takes its
# submitted_by from here, never from the request body.
LATEST_SUBMISSION = f"""
SELECT submission_id, submitted_by, submitted_at, note
FROM {_t('signoff_submissions')}
WHERE model_key = :model_key AND model_version <=> :model_version
ORDER BY submitted_at DESC, submission_id DESC
LIMIT 1
"""

# A review request, written by the app's service principal; submitted_by is the verified caller.
INSERT_SUBMISSION = f"""
INSERT INTO {_t('signoff_submissions')}
  (submission_id, model_key, model_version, submitted_by, submitted_at, note, identity_source,
   source_system)
SELECT :submission_id, :model_key, :model_version, :submitted_by, current_timestamp(), :note,
       :identity_source, 'mrm_app'
"""

# The version's current evidence pack hash, read at decision time (never cached). One row even
# when the publisher left duplicates: the latest built_at, then the same tie-break as the view.
# The source is configurable and may live outside the registry schema (contract 0.3, 3.3), so it
# is bound as one three-part name; the app only reads it.
EVIDENCE_PACK = """
SELECT evidence_hash, evidence_format, evidence_pack_uri, built_at
FROM IDENTIFIER(:evidence_packs)
WHERE model_key = :model_key AND model_version <=> :model_version
ORDER BY built_at DESC NULLS LAST, evidence_hash DESC
LIMIT 1
"""

# One row per condition of an approver's 'condition' decision; :rows is a JSON array.
INSERT_CONDITIONS = f"""
INSERT INTO {_t('signoff_conditions')}
  (condition_id, decision_id, description, owner, due_date, met_at, met_by, met_note)
SELECT inline(from_json(:rows, 'ARRAY<STRUCT<condition_id: STRING, decision_id: STRING,
  description: STRING, owner: STRING, due_date: DATE, met_at: TIMESTAMP, met_by: STRING,
  met_note: STRING>>'))
"""

def _first_met_sql(table: str) -> str:
    """Copy of ``osfi_mrm.registry.ops.first_met_sql`` (the app does not install that package):
    the first valid mark-met event per condition. tests/test_bundle_contract.py keeps them equal."""
    return (
        "(SELECT condition_id, met_at, met_by, met_note, met_op_id FROM (\n"
        "  SELECT condition_id, met_at, met_by, met_note, met_op_id,\n"
        "         row_number() OVER (PARTITION BY condition_id ORDER BY met_at, met_op_id)"
        " AS met_rank\n"
        f"  FROM {table}\n"
        "  WHERE met_at IS NOT NULL AND met_by IS NOT NULL AND met_op_id IS NOT NULL) ranked\n"
        " WHERE met_rank = 1)"
    )


_first_met = _first_met_sql(_t("signoff_conditions_met"))

# Met state comes only from mark-met events; setup appends legacy in-place values as events.
MODEL_CONDITIONS = f"""
SELECT c.condition_id, c.decision_id, c.description, c.owner, c.due_date,
       m.met_at, m.met_by, m.met_note, d.model_version, d.decided_by,
       m.met_at IS NULL AND c.due_date < current_date() AS overdue
FROM {_t('signoff_conditions')} c
JOIN {_t('signoff_decisions')} d ON d.decision_id = c.decision_id
LEFT JOIN {_first_met} m ON m.condition_id = c.condition_id
WHERE d.model_key = :model_key
ORDER BY m.met_at IS NULL DESC, c.due_date
"""

CONDITION_ITEM = f"""
SELECT c.condition_id, c.owner, m.met_at, m.met_by, m.met_op_id,
       d.model_key, d.decided_by, i.owner AS model_owner,
       i.details:developer::string AS developer
FROM {_t('signoff_conditions')} c
JOIN {_t('signoff_decisions')} d ON d.decision_id = c.decision_id
LEFT JOIN {_t('model_inventory')} i ON i.model_key = d.model_key
LEFT JOIN {_first_met} m ON m.condition_id = c.condition_id
WHERE c.condition_id = :condition_id
"""

# Marking a condition met appends an event; no condition row is ever changed (append-only
# tables). met_by is the verified caller; met_op_id is unique per request and keys the event, so
# the app can tell whether its event is the first valid one, which is the one that counts. The
# guards skip a condition that is unknown or already has a valid event.
MARK_CONDITION_MET = f"""
INSERT INTO {_t('signoff_conditions_met')} (condition_id, met_at, met_by, met_note, met_op_id)
SELECT c.condition_id, current_timestamp(), :met_by, :met_note, :met_op_id
FROM {_t('signoff_conditions')} c
WHERE c.condition_id = :condition_id
  AND NOT EXISTS (SELECT 1 FROM {_t('signoff_conditions_met')} e
                  WHERE e.condition_id = c.condition_id AND e.met_at IS NOT NULL
                    AND e.met_by IS NOT NULL AND e.met_op_id IS NOT NULL)
"""

# --- frameworks (docs/frameworks.md) -----------------------------------------------------------
# :model_key = '' means every model in the inventory.
FRAMEWORKS = f"""
SELECT r.framework_id, any_value(r.framework_title) AS title, any_value(r.issuer) AS issuer,
       any_value(r.jurisdiction) AS jurisdiction, any_value(r.review) AS review,
       any_value(r.reviewed_by) AS reviewed_by, any_value(r.reviewed_at) AS reviewed_at,
       count(*) AS requirements, max(r.loaded_at) AS loaded_at
FROM {_t('framework_requirements')} r
GROUP BY r.framework_id
ORDER BY r.framework_id
"""

FRAMEWORK_STATUS_COUNTS = f"""
SELECT framework_id, status, count(*) AS n
FROM {_t('framework_status')}
WHERE :model_key = '' OR model_key = :model_key
GROUP BY framework_id, status
"""

FRAMEWORK_REQUIREMENTS = f"""
SELECT r.ordinal, r.requirement_id, r.title, r.quote, r.page, r.controls, r.rationale,
       r.source_document, f.status, f.max_severity, f.failing_controls, f.pending_controls,
       f.failing_rules
FROM {_t('framework_requirements')} r
LEFT JOIN {_t('framework_status')} f
  ON f.framework_id = r.framework_id AND f.requirement_id = r.requirement_id
 AND f.model_key = :model_key
WHERE r.framework_id = :framework_id
ORDER BY r.ordinal
"""

CONTROLS = f"""
SELECT control_id, domain, stage, title, description
FROM {_t('controls')}
WHERE NOT coalesce(deprecated, false)
ORDER BY control_id
"""

MODEL_CONTROL_STATUS = f"""
SELECT control_id, domain, stage, title, state, automated, rules, failing_rules, max_severity,
       attestation_id, attestation, attested_for_all, evidence_uri, attestation_note,
       attested_by, attested_at, valid_until
FROM {_t('control_status')}
WHERE model_key = :model_key
ORDER BY CASE state WHEN 'gap' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END, control_id
"""

ATTESTATION_TARGET = f"""
SELECT i.model_key, i.model_version, i.owner AS model_owner,
       i.details:developer::string AS developer,
       (SELECT count(*) FROM {_t('controls')} c
        WHERE c.control_id = :control_id AND NOT coalesce(c.deprecated, false)) AS control_known
FROM {_t('model_inventory')} i
WHERE i.model_key = :model_key
"""

# For an institution-wide attestation (model_key '*'): only the control must exist.
CONTROL_KNOWN = f"""
SELECT count(*) AS control_known FROM {_t('controls')}
WHERE control_id = :control_id AND NOT coalesce(deprecated, false)
"""

# Written by the app's service principal, like the sign-off writes: attested_at comes from the
# warehouse; attested_by is the verified caller (see the module docstring).
INSERT_ATTESTATION = f"""
INSERT INTO {_t('control_attestations')}
  (attestation_id, model_key, model_version, control_id, status, evidence_uri, note,
   attested_by, attested_at, valid_until, identity_source, source_system)
SELECT :attestation_id, :model_key, nullif(:model_version, ''), :control_id, :status,
       nullif(:evidence_uri, ''), :note, :attested_by, current_timestamp(),
       CAST(nullif(:valid_until, '') AS DATE), :identity_source, 'mrm_app'
"""

ALL = {
    name: value
    for name, value in dict(globals()).items()
    if name.isupper() and isinstance(value, str) and name != "ALL"
}

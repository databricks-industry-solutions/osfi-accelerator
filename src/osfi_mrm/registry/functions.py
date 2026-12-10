"""Read-only UC functions: callable from SQL, Genie, deployment jobs and the managed MCP server."""

from __future__ import annotations


def assistant_function_ddl(catalog: str, registry_schema: str) -> list[str]:
    get_model_gaps_ddl = f"""
CREATE OR REPLACE FUNCTION {catalog}.{registry_schema}.get_model_gaps(model_key STRING)
RETURNS STRING
COMMENT 'Returns a newline-joined list of dimension:severity — message for all gap_findings rows matching model_key. Empty string if none. Used by the MRM assistant agent to surface gaps for a specific model.'
RETURN (
    SELECT array_join(
        collect_list(
            concat(dimension, ':', severity, ' — ', message)
        ),
        '\n'
    )
    FROM {catalog}.{registry_schema}.gap_findings
    WHERE model_key = get_model_gaps.model_key
)
"""
    list_models_by_gap_ddl = f"""
CREATE OR REPLACE FUNCTION {catalog}.{registry_schema}.list_models_by_gap(dimension STRING)
RETURNS STRING
COMMENT 'Returns a newline-joined list of distinct model_keys that have at least one gap finding in the given dimension. Used by the MRM assistant agent to identify which models are affected by a particular risk dimension.'
RETURN (
    SELECT array_join(
        collect_set(model_key),
        '\n'
    )
    FROM {catalog}.{registry_schema}.gap_findings
    WHERE dimension = list_models_by_gap.dimension
)
"""
    r = f"{catalog}.{registry_schema}"
    # Native read paths for sign-off: callable from SQL, Genie, notebooks, a deployment job's
    # approval gate, and the Databricks managed MCP server for UC functions.
    # Sign-off data contract 0.3, section 6 (deployment rule), plus the E-23 3.4 review triggers:
    # the latest approver decision is approve or condition, its evidence_hash is known and equals
    # the version's current hash in evidence_packs, and the state is approved or conditional (not
    # stale, not review_due, not decommissioned). A missing hash on either side is false.
    is_approved_ddl = f"""
CREATE OR REPLACE FUNCTION {r}.is_approved(model_key STRING, model_version STRING)
RETURNS BOOLEAN
COMMENT 'Deployment gate (sign-off data contract 0.3, section 6, plus E-23 3.4 review triggers). True only when the latest approver decision for the version is approve or condition, that decision carries an evidence_hash equal to the version current hash in evidence_packs, and signoff_status is approved or conditional. False when either hash is missing, and for a pending, rejected (including any decision value other than approve or condition), stale, breached, overdue, changed or decommissioned version.'
RETURN coalesce((
    SELECT max(signoff_state IN ('approved', 'conditional')
               AND decision IN ('approve', 'condition')
               AND evidence_hash IS NOT NULL AND current_evidence_hash IS NOT NULL
               AND lower(evidence_hash) = lower(current_evidence_hash))
    FROM {r}.signoff_status
    WHERE model_key = is_approved.model_key AND model_version = is_approved.model_version
), false)
"""
    get_signoff_ddl = f"""
CREATE OR REPLACE FUNCTION {r}.get_signoff(model_key STRING)
RETURNS STRING
COMMENT 'Sign-off state of a model: state, approver decision, who decided and when, next review date, and whether a monitoring threshold is breached. Empty string if the model is not in the inventory.'
RETURN (
    SELECT coalesce(first(concat_ws(' | ', concat('version ', model_version),
        concat('state ', signoff_state), concat('decision ', coalesce(decision, 'none')),
        concat('by ', coalesce(decided_by, '-')), concat('next review ', coalesce(CAST(next_review_date AS STRING), '-')),
        concat('breached ', CAST(coalesce(breached, false) AS STRING)))), '')
    FROM {r}.signoff_status WHERE model_key = get_signoff.model_key
)
"""
    due_ddl = f"""
CREATE OR REPLACE FUNCTION {r}.list_models_due_for_review()
RETURNS STRING
COMMENT 'Newline-joined model_key: state for every model waiting for a decision or due for review (pending, stale or review_due), for the review queue (E-23 3.4).'
RETURN (
    SELECT coalesce(array_join(collect_list(concat(model_key, ': ', signoff_state)), '\n'), '')
    FROM {r}.signoff_status WHERE signoff_state IN ('pending', 'stale', 'review_due')
)
"""
    appetite_ddl = f"""
CREATE OR REPLACE FUNCTION {r}.appetite_summary()
RETURNS STRING
COMMENT 'Risk appetite status (E-23 1.2, 2.2): one line per limit of the published model risk appetite, with the statement reference, actual vs limit, status (within, breach, no_data), mode (alert or block) and when a breach started. Empty string before the first refresh.'
RETURN (
    SELECT coalesce(array_join(collect_list(concat(
        statement_ref, ' ', title, ': ', coalesce(CAST(round(actual, 3) AS STRING), 'n/a'), ' ',
        operator, ' ', CAST(threshold AS STRING), ' -> ', status, ' [', mode, ']',
        coalesce(concat(' since ', CAST(breached_since AS STRING)), ''))), '\n'), '')
    FROM {r}.appetite_status
)
"""
    # Board reporting (E-23 1.1, 1.2): what the mrm-board-pack skill and Genie read.
    board_ddl = f"""
CREATE OR REPLACE FUNCTION {r}.board_summary()
RETURNS STRING
COMMENT 'Board / senior-management summary of model risk now: models by risk tier with approved (signoff_state approved or conditional), due for review, breached and high-severity findings; models by origin; open exemptions. One line per fact. Pair with appetite_summary() and material_changes(since).'
RETURN (
    SELECT concat_ws('\n',
      (SELECT concat('models: ', count(*), '; approved: ', count_if(approved), '; due for review: ',
                     count_if(review_trigger IS NOT NULL), '; breached: ', count_if(breached),
                     '; high-severity findings: ', coalesce(sum(high_findings), 0))
         FROM {r}.model_facts),
      (SELECT array_join(collect_list(concat('tier ', t, ': ', n, ' models, ', a, ' approved')), '\n')
         FROM (SELECT coalesce(risk_tier, 'unrated') AS t, count(*) AS n, count_if(approved) AS a
               FROM {r}.model_facts GROUP BY 1 ORDER BY 1)),
      (SELECT array_join(collect_list(concat('origin ', o, ': ', n)), '\n')
         FROM (SELECT origin AS o, count(*) AS n FROM {r}.model_facts GROUP BY 1 ORDER BY 1)))
)
"""
    changes_ddl = f"""
CREATE OR REPLACE FUNCTION {r}.material_changes(since DATE)
RETURNS STRING
COMMENT 'What changed since a date, for the board pack: sign-off decisions (approvals, conditions, rejections, exemptions, remediation plans), models retired, and models whose sign-off state changed. One line per change, newest first.'
RETURN (
    SELECT coalesce(array_join(collect_list(line), '\n'), '')
    FROM (
      SELECT concat(CAST(decided_at AS DATE), ' ', decision, ' ', role, ' ', model_key,
                    ' by ', decided_by) AS line, decided_at AS at
        FROM {r}.signoff_decisions WHERE decided_at >= material_changes.since
      UNION ALL
      SELECT concat(CAST(retired_at AS DATE), ' retired ', model_key, ' (', reason, ')'),
             retired_at
        FROM {r}.retired_models WHERE retired_at >= material_changes.since
      ORDER BY at DESC
      LIMIT 200)
)
"""
    security_ddl = f"""
CREATE OR REPLACE FUNCTION {r}.security_evidence(model_key STRING)
RETURNS STRING
COMMENT 'Pre-deployment security and operational-risk evidence for one model (OSFI B-13, E-21; E-23 3.5): endpoint, AI Gateway guardrails (safety, PII), rate limits, inference logging, broad access, external provider, deployment job, contingency, breach alerts, its deployment findings and any security attestation. One line per fact. Read by the mrm-security-assessment skill.'
RETURN (
    SELECT concat_ws('\n',
      (SELECT first(concat_ws('\n',
          concat('model: ', i.model_key, ' version ', coalesce(i.model_version, '-'),
                 ' tier ', coalesce(i.details:risk_tier::string, 'unrated'),
                 ' type ', coalesce(i.model_type, '-')),
          concat('endpoint: ', coalesce(i.endpoint_name, 'not served')),
          concat('guardrails: ', coalesce(i.details:guardrails::string, 'unknown'),
                 '; pii guardrail: ', coalesce(i.details:pii_guardrail::string, 'unknown')),
          concat('rate limited: ', coalesce(i.details:rate_limited::string, 'unknown'),
                 '; inference logging: ', coalesce(i.details:inference_logging::string, 'unknown')),
          concat('queryable by all users: ', coalesce(i.details:broad_access::string, 'unknown')),
          concat('external provider: ', coalesce(i.details:external_provider::string, 'none')),
          concat('deployment job: ', coalesce(i.details:deployment_job_id::string, 'none'),
                 ' ', coalesce(i.details:deployment_state::string, '')),
          concat('contingency (fallback): ', coalesce(i.details:fallback::string, 'none')),
          concat('breach alerts: ', coalesce(i.details:alert_count::string, '0'))))
         FROM {r}.model_inventory i WHERE i.model_key = security_evidence.model_key),
      (SELECT array_join(collect_list(concat('finding ', rule_id, ' (', severity, '): ', message)), '\n')
         FROM {r}.gap_findings
         WHERE model_key = security_evidence.model_key AND dimension = 'champion_alias'),
      (SELECT array_join(collect_list(concat('security attestation: ', decision, ' by ', decided_by,
                                             ' on ', CAST(decided_at AS DATE))), '\n')
         FROM {r}.signoff_decisions
         WHERE model_key = security_evidence.model_key AND role = 'security'))
)
"""
    return [get_model_gaps_ddl.strip(), list_models_by_gap_ddl.strip(), is_approved_ddl.strip(),
            get_signoff_ddl.strip(), due_ddl.strip(), appetite_ddl.strip(), board_ddl.strip(),
            changes_ddl.strip(), security_ddl.strip()]

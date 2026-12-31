-- Sign-off data contract 0.3: writer conformance checks (section 4).
-- Each check is one query that must return ZERO rows. A row is a violation, named by `check`.
-- Run every query after a writer is installed and on a schedule. Portable SQL.
-- Replace {catalog} and {schema}.

-- check: rationale_required (rule 1)
SELECT 'rationale_required' AS check_name, decision_id
FROM {catalog}.{schema}.signoff_decisions
WHERE role IN ('reviewer', 'approver') AND (rationale IS NULL OR TRIM(rationale) = '');

-- check: decider_is_not_submitter (rule 2)
SELECT 'decider_is_not_submitter' AS check_name, decision_id
FROM {catalog}.{schema}.signoff_decisions
WHERE role IN ('reviewer', 'approver') AND submitted_by IS NOT NULL
  AND LOWER(decided_by) = LOWER(submitted_by);

-- check: approver_is_not_reviewer (rule 2): the approver of a version did not review it
SELECT 'approver_is_not_reviewer' AS check_name, a.decision_id
FROM {catalog}.{schema}.signoff_decisions a
JOIN {catalog}.{schema}.signoff_decisions r
  ON r.model_key = a.model_key AND r.model_version = a.model_version AND r.role = 'reviewer'
WHERE a.role = 'approver' AND LOWER(a.decided_by) = LOWER(r.decided_by);

-- check: conditions_complete (rule 3): every condition row has an owner and a due date
SELECT 'conditions_complete' AS check_name, condition_id
FROM {catalog}.{schema}.signoff_conditions
WHERE owner IS NULL OR TRIM(owner) = '' OR due_date IS NULL;

-- check: met_once_and_attributed (3.2): met_at and met_by are set together
SELECT 'met_once_and_attributed' AS check_name, condition_id
FROM {catalog}.{schema}.signoff_conditions
WHERE (met_at IS NULL) <> (met_by IS NULL);

-- check: evidence_hash_format (rule 4): sha256 is 64 characters when present
SELECT 'evidence_hash_format' AS check_name, decision_id
FROM {catalog}.{schema}.signoff_decisions
WHERE evidence_hash IS NOT NULL AND LENGTH(evidence_hash) <> 64;

-- check: unique_decision_id (rule 6, append only): no duplicate ids
SELECT 'unique_decision_id' AS check_name, decision_id
FROM {catalog}.{schema}.signoff_decisions
GROUP BY decision_id HAVING COUNT(*) > 1;

-- check: provenance_recorded (3.1): every row says how decided_by was set and who wrote it
SELECT 'provenance_recorded' AS check_name, decision_id
FROM {catalog}.{schema}.signoff_decisions
WHERE role IN ('reviewer', 'approver')
  AND NOT (identity_source IS NULL AND source_system IS NULL AND evidence_hash IS NULL)
  AND (identity_source IS NULL OR identity_source NOT IN ('current_user', 'app_proxy_header')
       OR source_system IS NULL);
-- Rows with none of the 0.1 columns set predate the contract and are not checked.

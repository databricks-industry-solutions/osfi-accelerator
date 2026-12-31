-- Sign-off data contract 0.3, sections 3.4 and 6: the minimum deployment rule.
-- One row per (model_key, model_version) with an approver decision. contract_approved is true
-- only when the latest approver row (by decided_at, then decision_id) is approve or condition AND
-- its evidence_hash equals the version's current hash in evidence_packs (latest built_at), both
-- known. Any other decision value, a missing hash or a changed hash gives false (fail closed).
--
-- Portable SQL (window functions, no dialect-specific functions), so the same text runs on a
-- Databricks SQL warehouse and in the fixture test (tests/test_contracts.py, SQLite).
-- The accelerator's is_approved() is stricter: it also applies the E-23 review triggers
-- (overdue, breach, data change, rating change) and decommissioning. A system may be stricter;
-- it may not be looser.
-- Replace {catalog} and {schema}; point evidence_packs at the publisher's object if it lives
-- elsewhere.
CREATE OR REPLACE VIEW {catalog}.{schema}.contract_gate AS
WITH latest_decision AS (
    SELECT model_key, model_version, decision_id, decision, evidence_hash,
           ROW_NUMBER() OVER (PARTITION BY model_key, model_version
                              ORDER BY decided_at DESC, decision_id DESC) AS rn
    FROM {catalog}.{schema}.signoff_decisions
    WHERE role = 'approver'
),
latest_pack AS (
    SELECT model_key, model_version, evidence_hash,
           ROW_NUMBER() OVER (PARTITION BY model_key, model_version
                              ORDER BY built_at DESC) AS rn
    FROM {catalog}.{schema}.evidence_packs
)
SELECT d.model_key,
       d.model_version,
       d.decision_id,
       d.decision,
       d.evidence_hash AS decision_evidence_hash,
       p.evidence_hash AS current_evidence_hash,
       CASE WHEN d.decision IN ('approve', 'condition')
                 AND d.evidence_hash IS NOT NULL
                 AND p.evidence_hash IS NOT NULL
                 AND d.evidence_hash = p.evidence_hash
            THEN TRUE ELSE FALSE END AS contract_approved
FROM latest_decision d
LEFT JOIN latest_pack p
  ON p.model_key = d.model_key AND p.model_version = d.model_version AND p.rn = 1
WHERE d.rn = 1;

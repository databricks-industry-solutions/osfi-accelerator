-- @queryKey gaps_by_dimension
-- Count of individual gap findings per E-23 dimension across all models.
-- Paired with gaps_by_severity to show WHAT kinds of gaps exist (vs HOW severe).
-- @param catalog STRING = main
-- @param schema STRING = mrm_registry
SELECT
  CASE dimension
    WHEN 'registration'        THEN 'Registration'
    WHEN 'champion_alias'      THEN 'Champion Alias'
    WHEN 'ownership'           THEN 'Ownership'
    WHEN 'model_type'          THEN 'Model Type'
    WHEN 'data_lineage'        THEN 'Data Lineage'
    WHEN 'monitoring'          THEN 'Monitoring'
    WHEN 'eval_evidence'       THEN 'Eval Evidence'
    ELSE dimension
  END AS dimension_label,
  count(*) AS n
FROM IDENTIFIER(:catalog || '.' || :schema || '.gap_findings')
GROUP BY dimension
ORDER BY n DESC

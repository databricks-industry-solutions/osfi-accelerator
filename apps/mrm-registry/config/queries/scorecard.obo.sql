-- @param catalog STRING = main
-- @param schema STRING = mrm_registry
SELECT
  model_key,
  use_case,
  model_type,
  registration_status,
  endpoint_name,
  gap_count,
  max_severity,
  dimensions
FROM IDENTIFIER(:catalog || '.' || :schema || '.mrm_scorecard')
ORDER BY
  (CASE max_severity WHEN 'high' THEN 3 WHEN 'warn' THEN 2 WHEN 'info' THEN 1 ELSE 0 END) DESC,
  gap_count DESC

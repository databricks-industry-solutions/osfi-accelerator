-- @param catalog STRING = main
-- @param schema STRING = mrm_registry
SELECT
  coalesce(max_severity, 'none') AS severity,
  count(*) AS n
FROM IDENTIFIER(:catalog || '.' || :schema || '.mrm_scorecard')
GROUP BY 1
ORDER BY 1

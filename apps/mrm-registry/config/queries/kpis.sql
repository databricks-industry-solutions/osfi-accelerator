-- @param catalog STRING = main
-- @param schema STRING = mrm_registry
SELECT
  count(*) AS models_tracked,
  count_if(gap_count > 0) AS models_with_gaps,
  count_if(max_severity = 'high') AS high,
  count_if(max_severity = 'warn') AS warn,
  count_if(max_severity = 'info') AS info
FROM IDENTIFIER(:catalog || '.' || :schema || '.mrm_scorecard')

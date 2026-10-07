-- @param catalog STRING = main
-- @param schema STRING = mrm_registry
SELECT model_key
FROM IDENTIFIER(:catalog || '.' || :schema || '.mrm_scorecard')
ORDER BY model_key

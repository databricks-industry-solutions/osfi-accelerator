-- @param catalog STRING = main
-- @param schema STRING = mrm_registry
-- @param model_key STRING
SELECT dimension, severity, message, detail
FROM IDENTIFIER(:catalog || '.' || :schema || '.gap_findings')
WHERE model_key = :model_key

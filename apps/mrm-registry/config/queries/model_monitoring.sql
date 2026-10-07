-- @param catalog STRING = main
-- @param schema STRING = mrm_registry
-- @param model_key STRING
SELECT source, metric_name, metric_value, window_start, window_end
FROM IDENTIFIER(:catalog || '.' || :schema || '.monitoring_snapshots')
WHERE model_key = :model_key

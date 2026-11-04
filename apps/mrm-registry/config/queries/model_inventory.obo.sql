-- @param catalog STRING = main
-- @param schema STRING = mrm_registry
-- @param model_key STRING
SELECT model_key, use_case, model_type, registration_status, champion_version,
       endpoint_name, inference_table, owner, harvested_at
FROM IDENTIFIER(:catalog || '.' || :schema || '.model_inventory')
WHERE model_key = :model_key

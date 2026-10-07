-- @param catalog STRING = main
-- @param schema STRING = mrm_registry
-- @param model_key STRING
SELECT edge_type, target, provenance, context
FROM IDENTIFIER(:catalog || '.' || :schema || '.lineage_edges')
WHERE model_key = :model_key

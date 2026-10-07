"""UC functions the MRM assistant agent calls as tools."""

from __future__ import annotations


def assistant_function_ddl(catalog: str, registry_schema: str) -> list[str]:
    get_model_gaps_ddl = f"""
CREATE OR REPLACE FUNCTION {catalog}.{registry_schema}.get_model_gaps(model_key STRING)
RETURNS STRING
COMMENT 'Returns a newline-joined list of dimension:severity — message for all gap_findings rows matching model_key. Empty string if none. Used by the MRM assistant agent to surface gaps for a specific model.'
RETURN (
    SELECT array_join(
        collect_list(
            concat(dimension, ':', severity, ' — ', message)
        ),
        '\n'
    )
    FROM {catalog}.{registry_schema}.gap_findings
    WHERE model_key = get_model_gaps.model_key
)
"""
    list_models_by_gap_ddl = f"""
CREATE OR REPLACE FUNCTION {catalog}.{registry_schema}.list_models_by_gap(dimension STRING)
RETURNS STRING
COMMENT 'Returns a newline-joined list of distinct model_keys that have at least one gap finding in the given dimension. Used by the MRM assistant agent to identify which models are affected by a particular risk dimension.'
RETURN (
    SELECT array_join(
        collect_set(model_key),
        '\n'
    )
    FROM {catalog}.{registry_schema}.gap_findings
    WHERE dimension = list_models_by_gap.dimension
)
"""
    return [get_model_gaps_ddl.strip(), list_models_by_gap_ddl.strip()]

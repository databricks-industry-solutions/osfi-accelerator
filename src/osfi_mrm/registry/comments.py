"""UC COMMENTs on the registry — Genie and the assistant ground on these."""

from __future__ import annotations


def comment_statements(catalog: str, registry_schema: str) -> list[str]:
    r = f"{catalog}.{registry_schema}"
    return [
        (f"COMMENT ON SCHEMA {r} IS 'OSFI E-23 Model Risk Management registry: read-only"
        " aggregation of model governance evidence harvested from native MLflow/Unity Catalog"
        " assets.'"),
        (f"COMMENT ON TABLE {r}.model_inventory IS 'One row per governed model: identity, type,"
        " registration, serving endpoint, and pointers to its evidence.'"),
        (f"COMMENT ON TABLE {r}.gap_findings IS 'E-23 evidence gaps per model (dimension,"
        " severity info/warn/high).'"),
        # COMMENT ON VIEW is not supported on all runtimes; COMMENT ON TABLE works for views.
        (f"COMMENT ON TABLE {r}.mrm_scorecard IS 'MRM scorecard: each model with its gap count,"
        " worst severity, and gap dimensions — the primary Genie query surface.'"),
        (f"COMMENT ON TABLE {r}.harvest_scopes IS 'Config: extra discovery scopes (catalog or"
        " catalog.schema) added at runtime via manage_scope; the bundle discovery_scopes"
        " variable is always included.'"),
        (f"ALTER TABLE {r}.model_inventory ALTER COLUMN model_key COMMENT 'Unique model"
        " identifier shared across all registry tables: the UC model full name"
        " (catalog.schema.model) or catalog.schema.exp:<experiment>@<experiment_id> for"
        " experiment-only models.'"),
        (f"ALTER TABLE {r}.model_inventory ALTER COLUMN model_type COMMENT 'Algorithmic family"
        " (e.g. classifier, regressor, glm, simulation, agent).'"),
        (f"ALTER TABLE {r}.model_inventory ALTER COLUMN registration_status COMMENT 'registered"
        " (in the UC model registry) or unregistered (experiment-only).'"),
        (f"ALTER TABLE {r}.model_inventory ALTER COLUMN endpoint_name COMMENT 'Serving endpoint"
        " name if the model is deployed; null otherwise.'"),
        (f"ALTER TABLE {r}.gap_findings ALTER COLUMN dimension COMMENT 'E-23 evidence dimension:"
        " registration, champion_alias, ownership, model_type, data_lineage, monitoring,"
        " eval_evidence.'"),
        (f"ALTER TABLE {r}.gap_findings ALTER COLUMN severity COMMENT 'Gap severity: info"
        " (advisory) < warn (attention needed) < high (must remediate).'"),
    ]

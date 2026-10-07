# Architecture

The accelerator is a read-only aggregation layer. Model teams keep using native Databricks
capabilities; the accelerator harvests the resulting evidence into one Unity Catalog schema and
analyses it against OSFI E-23 evidence dimensions. It never writes to the source models,
experiments, endpoints or monitors.

![Architecture](images/architecture.png)

## Jobs

| Job (bundle key) | Display name | Purpose |
|---|---|---|
| `osfi_mrm_install` | OSFI MRM - install | Orchestrates `setup`, `sample_models`, `mrm_refresh`, `mrm_validate` in that order |
| `mrm_setup` | OSFI MRM - setup | Creates schemas, registry tables, `mrm_scorecard` view, assistant functions, comments, app grants and the Genie space |
| `sample_models` | OSFI MRM - sample models | Builds the four synthetic sample workloads |
| `mrm_refresh` | OSFI MRM - refresh | Discovers models in scope, harvests evidence, writes the registry, runs the gap rules. Scheduled, deployed paused |
| `mrm_validate` | OSFI MRM - validate | Checks registry invariants (unique keys, valid dimensions and severities, referential integrity, scorecard completeness) |
| `mrm_assistant` | OSFI MRM - assistant (optional) | Registers, evaluates and deploys the governance Q&A agent |
| `mrm_teardown` | OSFI MRM - teardown | Removes runtime-created resources (see below) |

The app is deployed as `mrm-registry-<target>`.

## Data flow

1. **Scopes.** The scope list is the `discovery_scopes` bundle variable plus any active rows in
   `harvest_scopes` (added at runtime with `notebooks/manage_scope.py`). A scope is a catalog or a
   `catalog.schema`.
2. **Discover.** For every schema in scope, all Unity Catalog registered models are listed, except
   those tagged `mrm_exclude=true`. MLflow experiments tagged `mrm_in_scope=true` are added as
   experiment-only models; their location comes from the `mrm_schema` tag or the first logged
   input table. A registered model wins over an experiment-only model that shares its run or
   experiment, so nothing is counted twice. A model, experiment or schema that cannot be read is
   skipped with a warning; the run continues with the rest.
3. **Harvest.** Per model the harvester reads registry metadata (champion alias, tags, owner),
   the training run (parameters, dataset inputs), the `resources` block of the logged `MLmodel`
   (serving endpoints and Unity Catalog functions the model depends on), the model's own serving
   endpoint with its AI Gateway inference table, the data-quality monitors on the model's own tables
   (see below), and,
   for `model_type=agent`, the latest MLflow GenAI evaluation run.
4. **Registry.** Records are written to the five registry tables.
5. **Gaps.** `osfi_mrm.gaps.rules.analyze_model` evaluates each model and writes `gap_findings`.
   Re-running is idempotent and a closed gap disappears.
6. **Prune.** Models in an in-scope location that were not discovered this run (deleted, or newly
   excluded) are purged from all registry tables. Models whose discovery or harvest failed this
   run keep their previous rows. A scope that has registry rows but in which discovery found no
   models at all is not pruned (a warning is printed), because an empty result there usually
   means a permission or naming problem rather than an empty estate. The refresh summary lists
   the failed keys under `failed`.
7. **Surface.** The `mrm_scorecard` view aggregates findings per model. The app and the Genie space
   read the tables and the view.

### Attribution rules

- **Monitors** are attributed to a model only if the monitored table is the model's AI Gateway
  inference table, or is listed in the model's `mrm_monitored_tables` tag (fully qualified names,
  comma-separated, in any schema). The harvester asks the data-quality monitor API
  (`w.data_quality.get_monitor`) for exactly those tables, once per table per run; a table without
  a monitor (or a monitor deleted since the last run) is simply not credited. Monitors are never
  found by scanning a schema, so a monitor that merely sits in the same schema is not credited.
- **Unity Catalog functions and serving endpoints** a model depends on come from its own `MLmodel`
  resources, never from a schema listing. They become asserted `model` lineage edges.
- **A model's own endpoint** is the endpoint whose served entity is that registered model.

## Registry schema

Tables live in `<catalog>.<registry_schema>`.

### `model_inventory`

One row per governed model.

| Column | Type | Meaning |
|---|---|---|
| `model_key` | STRING | Identifier shared by all registry tables: the Unity Catalog model full name, or `catalog.schema.exp:<experiment>@<experiment_id>` for experiment-only models (`<experiment>` is the last segment of the experiment path) |
| `catalog`, `schema` | STRING | Location of the model (or, for experiment-only models, the resolved location) |
| `use_case` | STRING | `mrm_use_case` tag, else the model or experiment name |
| `registered_model_name` | STRING | Unity Catalog full name; null if unregistered |
| `model_version` | STRING | Version harvested |
| `champion_version` | STRING | Version behind the `champion` alias; null if no alias |
| `model_type` | STRING | Algorithmic family, e.g. classifier, regressor, glm, simulation, agent |
| `owner` | STRING | Unity Catalog owner (registered) or `mrm_owner` tag (experiment-only) |
| `experiment_id`, `run_id` | STRING | MLflow experiment and run backing the model |
| `endpoint_name` | STRING | The model's own serving endpoint; null if not served |
| `inference_table` | STRING | AI Gateway inference table of that endpoint |
| `monitor_tables` | ARRAY<STRING> | Monitored tables attributed to the model |
| `uc_functions` | ARRAY<STRING> | Unity Catalog functions from the model's resources |
| `registration_status` | STRING | `registered` or `unregistered` |
| `harvested_at` | TIMESTAMP | Time of the harvest |
| `details` | VARIANT | Extras: `resources`, `upstream_models`, `config_fingerprint`, `risk_tier` |

### `lineage_edges`

| Column | Type | Meaning |
|---|---|---|
| `model_key` | STRING | Source model |
| `edge_type` | STRING | `data` (input table) or `model` (upstream model, endpoint or function) |
| `target` | STRING | The table, model, endpoint or function |
| `provenance` | STRING | `native` (logged by MLflow, e.g. `mlflow.log_input`) or `asserted` (declared by tag or resources) |
| `context` | STRING | e.g. `training_input`, `upstream_model`, `serving_endpoint`, `uc_function` |
| `harvested_at` | TIMESTAMP | Time of the harvest |

### `monitoring_snapshots`

| Column | Type | Meaning |
|---|---|---|
| `model_key` | STRING | Model |
| `source` | STRING | `monitor_profile`, `monitor_drift` (liveness row counts of the metric tables) or `genai_eval` (scorer metrics) |
| `metric_name` | STRING | e.g. `profile_metrics_rows`, `stays_advisory/mean` |
| `metric_value` | DOUBLE | Value |
| `window_start`, `window_end` | TIMESTAMP | Metric window, when known |
| `harvested_at` | TIMESTAMP | Time of the harvest |

### `gap_findings`

| Column | Type | Meaning |
|---|---|---|
| `model_key` | STRING | Model |
| `dimension` | STRING | `registration`, `champion_alias`, `ownership`, `model_type`, `data_lineage`, `monitoring`, `eval_evidence` |
| `severity` | STRING | `info` < `warn` < `high` |
| `message`, `detail` | STRING | Human-readable finding and the evidence behind it |
| `analyzed_at` | TIMESTAMP | Time of the analysis |

### `harvest_scopes`

| Column | Type | Meaning |
|---|---|---|
| `scope` | STRING | Catalog or `catalog.schema` added at runtime |
| `active` | BOOLEAN | False once removed |
| `added_at`, `added_by` | TIMESTAMP, STRING | Audit fields |

### `mrm_scorecard` (view)

Per model: `model_key`, `schema`, `use_case`, `model_type`, `registration_status`,
`endpoint_name`, `gap_count`, `max_severity` and `dimensions`. This is the primary Genie surface.

### Functions

`get_model_gaps(model_key)` and `list_models_by_gap(dimension)` are the Unity Catalog functions the
optional assistant calls as tools.

## Genie space

The space is created by the setup job, not by the bundle, because the Genie API needs the tables to
exist first. Setup records the space id as the registry schema property `osfi_mrm.genie_space_id`,
grants the app service principal `CAN_RUN`, and the app reads the property at startup, so the app
must be restarted (`databricks bundle run mrm_registry`) after the first install or after setup
recreates a deleted space. Genie runs on
behalf of the signed-in user, so each viewer needs `CAN_RUN` on the space and `SELECT` on the
registry tables.

## Ownership safety and teardown

Setup marks the registry and samples schemas it creates with the schema property
`osfi_mrm.managed=true` and refuses to run if either schema already exists without the marker.
Teardown (`mrm_teardown`) only touches marked schemas:

- deletes serving endpoints that serve, or are rolling out, models in those schemas. If any
  endpoint delete fails (other than "not found"), teardown stops with the errors and drops nothing;
- deletes data-quality monitors on tables in those schemas;
- deletes the recorded Genie space;
- by default (`drop_schemas=true`), removes the `experiments` and `monitoring` folders under the bundle
  workspace directory and runs `DROP SCHEMA ... CASCADE` on both schemas. The folders are deleted
  only when at least one schema is managed and the directory is a bundle folder (its path contains
  `/.bundle/`); otherwise teardown skips them with a warning.

It is safe to re-run. `databricks bundle destroy` then removes the jobs, app and bundle files
(`scripts/cleanup.sh` runs both).

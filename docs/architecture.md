# Architecture

The accelerator connects model development, evaluation, independent approval, serving and
monitoring through a shared evidence registry. The refresh job reads native Databricks assets
and checks their evidence with deterministic rule packs (OSFI E-23 supplies the initial example).
Separate example jobs train and deploy models through an approval gate. The app records human
decisions. See the [walkthrough](model-lifecycle.md) and [three model classes](model-classes.md).

![Architecture](images/architecture.png)

## Jobs

| Job (bundle key) | Display name | Purpose |
|---|---|---|
| `osfi_mrm_install` | OSFI MRM - install | Orchestrates `setup`, `sample_models`, `mrm_refresh`, `mrm_validate` in that order |
| `mrm_setup` | OSFI MRM - setup | Creates schemas, registry tables, `mrm_scorecard` and `signoff_status` views, assistant functions, comments, app grants and the Genie space |
| `sample_models` | OSFI MRM - sample models | Builds the four synthetic sample workloads |
| `mrm_model_lifecycle` | MRM - single model lifecycle | Explicit train, approval-gated serve, and monitor steps for an MLflow ML model |
| `mrm_model_classes` | MRM - custom LLM and model service lifecycle | Register, evaluate, approve, serve/use and monitor custom LLMs and model services |
| `mrm_refresh` | OSFI MRM - refresh | Discovers models in scope, harvests evidence, writes the registry, evaluates the rule packs and writes `rule_catalog`. Scheduled, deployed paused |
| `mrm_validate` | OSFI MRM - validate | Checks registry invariants (unique keys, valid dimensions and severities, referential integrity, scorecard completeness) |
| `mrm_load_guidelines` | OSFI MRM - load guidelines (optional) | Archives source PDFs/XLSX workbooks by hash, parses cited elements, and creates the section index and guideline table functions |
| `mrm_prevalidate` | OSFI MRM - pre-validate (optional) | Agentic pre-validation of models against a guideline; writes `prevalidation_runs` / `prevalidation_findings` ([agentic-evaluation.md](agentic-evaluation.md)) |
| `mrm_propose_rules` | OSFI MRM - propose rules (optional) | Reads a parsed guideline section by section and writes rule candidates to `rule_candidates` |
| `mrm_teardown` | OSFI MRM - teardown | Removes runtime-created resources (see below) |

The bundle deploys the Flask app as `mrm-registry-<target>`. Registry access uses the signed-in
user's identity in either storage backend. [Lakebase](lakebase.md) provides pooled operational
reads and transactional decision entry. UC retains analytical evidence and deployment functions;
explicit synchronization transfers evidence to Lakebase and decisions back to UC. Live
PostgreSQL views reflect decisions immediately; UC consumers see them after synchronization.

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
3. **Harvest.** Per model the harvester reads registry metadata (candidate then champion alias,
   otherwise latest version, plus tags and owner),
   the training run (parameters, dataset inputs), the `resources` block of the logged `MLmodel`
   (serving endpoints and Unity Catalog functions the model depends on), the model's own serving
   endpoint with its AI Gateway inference table, the data-quality monitors on the model's own tables
   (see below), and,
   for `model_type=agent`, the latest MLflow GenAI evaluation run.
4. **Registry.** Refresh replaces current evidence rows. Lifecycle evaluations append immutable
   records to `evaluation_runs`, keyed to a numbered model version or service configuration digest.
5. **Gaps.** The active rules of every pack in `src/osfi_mrm/rules/packs/` are evaluated per model
   (`osfi_mrm.gaps.rules.analyze_model`) over its inventory row, edges, snapshots and sign-off
   decisions; results go to `gap_findings` and the rules to `rule_catalog`.
   Re-running is idempotent and a closed gap disappears.
6. **Prune.** Models in an in-scope location that were not discovered this run (deleted, or newly
   excluded) leave the current inventory. The registry archives their last evidence and retains
   historical evaluations and decisions. Models whose discovery or harvest failed this
   run keep their previous rows. A scope that has registry rows but in which discovery found no
   models at all is not pruned (a warning is printed), because an empty result there usually
   means a permission or naming problem rather than an empty estate. The refresh summary lists
   the failed keys under `failed`.
7. **Surface.** The `mrm_scorecard` view aggregates findings per model. Genie reads UC. The app
   reads UC through a warehouse during migration or the operational Lakebase copy after sync.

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

## Data model

The UC registry lives in `<catalog>.<registry_schema>`. Model evidence uses `model_key`; scopes,
frameworks, rules and appetite policies use their own identifiers. Lakebase maintains an
operational copy in the explicitly selected PostgreSQL schema.

| Table or view | Written by | Grain | Role |
|---|---|---|---|
| `model_inventory` | refresh (harvest) | one row per model | Identity, version, owner, serving, pointers to evidence |
| `lineage_edges` | refresh (harvest) | model × edge | Data inputs (native) and upstream models, endpoints, functions (asserted) |
| `monitoring_snapshots` | refresh (harvest) | model × metric | Monitor liveness and GenAI evaluation scores |
| `model_documentation` | refresh (harvest) | one row per model | The evidence pack's narrative: descriptions, version history, run params and metrics, flavors and signature, notebook cells, data inputs |
| `evaluation_runs` | lifecycle evaluation recorder | evaluation event × model revision | Append-only performance metrics, dataset digest, MLflow run/artifacts, thresholds, outcome and actor provenance |
| `harvest_scopes` | `manage_scope` | scope | Extra discovery scopes |
| `gap_findings` | refresh (rule packs) | model × rule hit | **Deterministic** findings, with `rule_id`, `guideline`, `requirement` |
| `rule_catalog` | refresh | rule | The rules evaluated, active or proposed |
| `rule_candidates` | propose rules | proposal | Agent-proposed rules awaiting review |
| `signoff_decisions` | app (sign-off form, as the user) | decision | Reviewer / approver decisions, append only (audit; never purged) |
| `retired_models` | refresh / scope removal | retired model | Last inventory row, versions and lineage of each model that left scope (E-23 3.6; never purged) |
| `guideline_catalog` | load guidelines | guideline | The catalog from `guidelines/MANIFEST.md`: title, regulator, jurisdiction, dates, status, supersedes, source, loaded |
| `guideline_elements`, `guideline_sections` | load guidelines | element, section | Source text and digest, retained source path, and PDF page/image or Excel worksheet/cell references (keyed by `guideline`) |
| `prevalidation_runs` | pre-validate | model × guideline × run | **Agentic** run status, verdict counts, summary (audit; never purged) |
| `prevalidation_findings` | pre-validate | run × requirement | Requirement verdicts with `element_id` citations |
| `mrm_scorecard` (view) | setup | model | Risk tier and materiality, gap count, worst severity, dimensions |
| `signoff_status` (view) | setup | model × version | Sign-off state from the latest approver decision |
| `prevalidation_latest` (view) | setup | model × version × guideline × requirement | Findings of the newest successful pre-validation run |

`gap_findings` and `prevalidation_findings` answer different questions and are never merged.
Gap findings are reproducible evidence checks. Pre-validation findings are an advisory reading of
the documentation against the guideline text; see [agentic-evaluation.md](agentic-evaluation.md).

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
| `model_version` | STRING | Selected candidate/champion/latest artifact version, or explicit service configuration revision |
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
| `details` | VARIANT | Extras include `model_class`, `serving_target`, `resources`, `upstream_models`, `config_fingerprint` and `risk_tier` |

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
| `dimension` | STRING | Declared by the rule: `registration`, `champion_alias`, `ownership`, `model_type`, `data_lineage`, `monitoring`, `eval_evidence` (and `approval` once the sign-off rules are active) |
| `severity` | STRING | `info` < `warn` < `high` |
| `message`, `detail` | STRING | Human-readable finding and the evidence behind it |
| `analyzed_at` | TIMESTAMP | Time of the analysis |
| `rule_id`, `guideline`, `requirement` | STRING | The rule that raised the finding, its guideline, and the requirement anchor (e.g. E-23 `3.6`). Added to older registries on the first refresh |

### `harvest_scopes`

| Column | Type | Meaning |
|---|---|---|
| `scope` | STRING | Catalog or `catalog.schema` added at runtime |
| `active` | BOOLEAN | False once removed |
| `added_at`, `added_by` | TIMESTAMP, STRING | Audit fields |

### `rule_catalog`

One row per rule in the shipped packs, replaced on every refresh: `pack`, `pack_version`,
`guideline`, `rule_id`, `dimension`, `requirement`, `requirement_title`, `title`, `status`
(`active` / `proposed`), `severities`, `citation`, `source` (`authored` / `agent`), `loaded_at`.

### `rule_candidates`

Rules proposed by the optional propose job, one row per proposal: `candidate_id`, `pack`,
`guideline`, `section`, `element_ids`, `rule_id`, `rule_json`, `status` (`proposed` / `accepted` /
`rejected`), `validation_errors`, `dry_run_hits`, `proposed_by`, `proposed_at`, `reviewed_by`,
`reviewed_at`. See [rule-packs.md](rule-packs.md).

### `signoff_decisions`

One row per sign-off decision by a model owner, reviewer or approver (`approve` / `condition` /
`reject`). The app writes it (append only, as the signed-in user, separation of duties enforced),
never the harvester, and pruning never purges it. Columns are listed in [signoff.md](signoff.md).

### `signoff_status` (view)

Per inventory model and version: `signoff_state` (`pending`, `approved`, `conditional`,
`rejected`, `review_due`), taken from the latest approver decision, plus the latest reviewer
decision.

### `guideline_elements` and `guideline_sections`

`guideline_elements` holds parsed PDF passages or Excel requirement rows. Shared columns include
`guideline`, `element_id`, `element_type`, `content`, `source_path`, `source_modified`, `parsed_at`,
`source_sha256`, `source_locator` and `source_snapshot`. The loader retains each original under
`guidelines/sources/<key>/<digest>.<extension>`. PDF passages also carry `page_id`, a bounding box
(`x1`, `y1`, `x2`, `y2`) and `image_uri` for page highlighting. Excel passages identify worksheet
cells and leave image fields null. Only changed content needs parsing.
`guideline_sections`: `guideline`, `section_id`,
`section_title`, `section_page`, `first_element_id`, `last_element_id`, `n_elements`. A section
starts at each PDF section header/title or Excel requirement row. Read them through `list_guidelines()`,
`get_guideline_sections(guideline_name)` and `get_guideline_section(guideline_name, section)`.
The [framework control manual](framework-controls-manual.md) explains ingestion, definitions,
review and publication, including immutable source excerpts in draft-rule citations.

### `model_documentation`

One row per model, replaced on every refresh. It holds `model_key` and `model_version`; the
`model_description`, `version_description` and `run_description`; and JSON columns `model_tags`,
`version_tags`, `versions` (version, created, creator, description, status, run, aliases),
`params`, `metrics`, `run_tags`, `artifacts` (flavors, signature, top-level files), `notebook`
(cells: type, source, text output) and `data_dependencies`. It also has `notebook_path`, `errors`
(the parts that could not be read) and `harvested_at`. Harvesting is best effort, so a model whose
documentation cannot be read is still inventoried.

### `guideline_catalog`

One row per catalog entry in `guidelines/MANIFEST.md`, plus any loaded PDF that is not in the
catalog (`status = uncatalogued`). Columns: `guideline`, `title`, `regulator`, `jurisdiction`,
`published`, `effective`, `status` (`current` / `superseded`), `supersedes`, `source`, `loaded`,
`updated_at`.

### `prevalidation_runs`

One row per run: `run_id`, `model_key`, `model_version`, `guideline`, `endpoint`, `status`
(`succeeded` / `failed`), `error`, `domains`, `verdict_counts` (JSON), `summary` (JSON with `scope`,
`pov` and `confidence`), `notes` (JSON per domain: point of view and caveats), `started_at`,
`finished_at`.

### `prevalidation_findings`

One row per assessed requirement: `run_id`, `model_key`, `model_version`, `guideline`, `domain`,
`section_id`, `section_title`, `anchor` (the regulator's own anchor), `requirement`, `stage`
(`development` / `later` / `n/a`), `verdict` (`ready`, `strengthen`, `missing`, `over_indexed`,
`deferred`, `not_applicable`), `evidence`, `rationale`, `next_step`, `element_ids`, `cited`,
`assessed_at`.

### `mrm_scorecard` (view)

Per model: `model_key`, `schema`, `use_case`, `model_type`, `registration_status`,
`endpoint_name`, `gap_count`, `max_severity` and `dimensions`. This is the primary Genie surface.

### Functions

`get_model_gaps(model_key)` and `list_models_by_gap(dimension)` are the Unity Catalog functions the
Genie and the managed MCP server can call.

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

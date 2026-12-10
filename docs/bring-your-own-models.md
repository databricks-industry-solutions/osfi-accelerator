# Bring your own models

The sample workloads are only the default scope. Pointing the accelerator at your own models
needs no change to how those models are built: a model registered in Unity Catalog is inventoried
as is. Tags refine what the registry shows and let you opt experiment-only models in or out.

## Scope

A scope is a Unity Catalog **catalog** (`finance`) or a **schema** (`finance.risk_models`). A
catalog scope covers every schema in it except `information_schema`.

| Where set | How | When to use |
|---|---|---|
| Bundle variable | `--var discovery_scopes=finance,ins.actuarial` (comma-separated) | The scopes that define your estate; version-controlled with the deployment |
| Runtime | Run `notebooks/manage_scope.py` in the workspace with action `add`, `remove` or `remove-model` | Trying a scope, or changing scope without redeploying |

The effective scope is the bundle variable plus the active runtime scopes. Bundle scopes cannot be
removed with `manage_scope`; change the variable and redeploy. `manage_scope` acts on the
`harvest_scopes` table, and `remove` purges models that no remaining scope still covers; the
`list` action shows current scopes. Run `mrm_refresh` after a change (or wait for its schedule).

The default is only the samples schema. Widen it for a real inventory.

**Pruning.** On every refresh, a model that is in an in-scope location but was not discovered
(deleted, moved, or tagged `mrm_exclude=true`) is archived to `retired_models` and removed from the
current-state tables (`model_inventory`, `lineage_edges`, `monitoring_snapshots`,
`gap_findings`). Removing it from source therefore removes it from the inventory on the next
refresh. Its audit records (sign-off decisions and conditions, attestations, pre-validation
results, history) and its `model_documentation` row are kept.

**Scheduling.** `mrm_refresh` is deployed with its schedule paused. Unpause it in the Jobs UI or
see [configuration.md](configuration.md).

## Tag contract

Tags use the `mrm_` namespace. For `use_case`, `owner`, `model_type`, `risk_tier`,
`monitored_tables`, `schema`, `upstream_models` and `config_fingerprint`, the plain key (without
`mrm_`) is read as a fallback so assets tagged before this contract still resolve. The
`mrm_`-prefixed key wins when both exist. `mrm_exclude` also falls back to `exclude`; `mrm_in_scope`
has no fallback (experiments are found by searching for the prefixed tag).

Write the prefixed keys. Unity Catalog rejects `.` and `=` in model tag keys, and a plain key such
as `model_type` may be restricted by a governed tag policy in your account, in which case setting
it on a Unity Catalog model or version fails.

Where several locations are listed, the first one that has the tag wins.

| Key | Where to set it | Meaning | Fallback key |
|---|---|---|---|
| `mrm_in_scope` | MLflow experiment | `true` opts an experiment-only model in; the latest finished run is harvested. Not needed for Unity Catalog models | none |
| `mrm_exclude` | UC registered model, experiment, or latest run | `true` removes the model from the inventory (and prunes it) | `exclude` |
| `mrm_use_case` | UC registered model (registered) or run then experiment (experiment-only) | Business use case shown in the registry. Default: model name, or experiment name | `use_case` |
| `mrm_model_type` | UC model version, then registered model, then run | Algorithmic family (classifier, regressor, glm, simulation, agent). Missing type is a gap; `agent` enables the GenAI evaluation check | `model_type` |
| `mrm_owner` | Run (experiment-only models only) | Accountable owner. For registered models the Unity Catalog owner is used, not a tag | `owner` |
| `mrm_risk_tier` | UC model version, then registered model, then run | Governance risk tier; stored in `details` | `risk_tier` |
| `mrm_materiality` | UC model version, then registered model, then run | Materiality, an input to the model risk rating (`HIGH`, `MEDIUM`, `LOW`); stored in `details.materiality` | `model_materiality` |
| `mrm_complexity` | UC model version, then registered model, then run | Complexity, an input to the model risk rating (`HIGH`, `MEDIUM`, `LOW`); stored in `details.complexity` | `model_complexity` |
| `mrm_review_status` | UC model version, then registered model, then run | Where the model is in review (`REQUESTED`, `IN_REVIEW`, `REVIEWED`); stored in `details.review_status` | `model_review` |
| `mrm_model_origin` | UC model version, then registered model, then run | E-23 Appendix 1 model origin: `internal`, `vendor`, `open_source` or `third_party_data`; stored in `details.origin`. Not guessed: untagged models show the field as missing | `model_origin` |
| `mrm_developer` | UC model version, then registered model, then run | E-23 Appendix 1 model developer (a person or team). Default: the identity that created the champion version (or the run); stored in `details.developer` | `developer` |
| `mrm_deployed_on` | UC model version, then registered model, then run | Date deployed into production (`YYYY-MM-DD`). Default for served models: when the endpoint's live config last changed; stored in `details.deployed_at` | `deployed_on` |
| `mrm_status` | UC registered model, then version, then run | `active` (default) or `decommissioned` (E-23 3.6). Set it with `osfi_mrm.actions.decommission_model()`. A decommissioned model stays in the inventory; a rule flags it if it is still served | `status` |
| `mrm_retain_until` | UC registered model | Date (`YYYY-MM-DD`) until which a decommissioned model is kept as a benchmark or fallback | `retain_until` |
| `mrm_fallback` | UC model version, then registered model | Contingency for unavailability or failure: a fallback model URI or procedure. Required for high-risk served models | `fallback` |
| `mrm_exposure` | UC model version, then registered model, then run | A number for exposure-weighted reporting and appetite (for example, the portfolio size the model drives); stored in `details.exposure` | `model_exposure` |
| `mrm_output_tables` | UC model version, then registered model | Comma-separated tables the model writes its outputs to (batch scores); their readers in `system.access.table_lineage` become the model's users in `model_consumers` | `output_tables` |
| `mrm_schema` | Run, then experiment | `catalog.schema` where an experiment-only model lives, for scope matching. Default: the schema of the first logged input table | `schema` |
| `mrm_monitored_tables` | UC model version, then registered model, then run | Comma-separated fully qualified tables whose data-quality monitors count as this model's monitoring evidence | `monitored_tables` |
| `mrm_upstream_models` | Run, then registered model | Model URI of an upstream model; becomes an asserted `model` lineage edge (model of models) | `upstream_models` |
| `mrm_config_fingerprint` | Run, then registered model | Configuration fingerprint stored in `details` (parameter `config_fingerprint` is also read) | `config_fingerprint` |

Experiment-only models should also carry the plain run tag `registration_status=unregistered`,
which the registry records as `registration_status`. Without it the registration gap is reported
as `warn` instead of `info`.

### Governed tags

`mrm_materiality`, `mrm_complexity` and `mrm_review_status` have fixed values. Define them as
Unity Catalog **governed tags** with allowed values, so the values stay consistent across
teams. The set is kept small on purpose. Materiality and complexity are inputs to a risk rating,
and review status signals that a review was requested. Free-form documentation (selection
rationale, explainability approach, limitations) belongs in the model and run descriptions and
the training notebook, which the evidence pack and the pre-validation agent read. It does not
belong in tags.

The fallback keys are the names used by the internal MRM prototype the evidence pack follows, so
models tagged that way resolve without being re-tagged.

### Documentation the evidence pack reads

The refresh job also harvests each model's documentation into `model_documentation`:

- the registered-model and version descriptions,
- the version history and aliases,
- the training run's description (`mlflow.note.content`, set with
  `mlflow.set_tag("mlflow.note.content", ...)`), parameters, metrics and dataset inputs,
- the logged model's flavors and signature, and
- the training notebook's cells, including text outputs when the run came from a job.

Writing these well is the single most effective way to improve both the evidence pack and the
pre-validation verdicts. The credit PD sample shows a fully documented model; the other samples
are deliberately thin.

## Examples

**An existing Unity Catalog model: no tags needed.** Add its catalog or schema to
`discovery_scopes`. It is inventoried with its champion alias, owner, lineage, serving endpoint and
monitors as the platform already records them. Gaps appear where evidence is missing, for example a
missing `champion` alias or no monitoring.

**Opting in an experiment-only model.**

```python
import mlflow

mlflow.set_experiment("/Shared/experiments/claims_frequency")
mlflow.set_experiment_tag("mrm_in_scope", "true")
with mlflow.start_run():
    mlflow.log_input(dataset, context="training")  # dataset backed by a Delta table
    mlflow.set_tags({
        "mrm_use_case": "claims_frequency",
        "mrm_model_type": "glm",
        "mrm_owner": "actuarial-team",
        "registration_status": "unregistered",
    })
```

The model is keyed `<catalog>.<schema>.exp:claims_frequency@<experiment_id>`; the schema is taken
from the logged input table unless you set `mrm_schema`. The `mrm_schema` value and the input table's catalog and
schema must be plain identifiers (letters, digits, underscores); an experiment with any other value
is skipped with a warning.

The key combines the last segment of the experiment path with the experiment id, for example
`<catalog>.<schema>.exp:claims_frequency@1234567890`. The id is always present, so two opted-in
experiments with the same leaf name in one schema (for example `/Shared/pricing/claims_frequency`
and `/Shared/reserving/claims_frequency`) get distinct keys, and a model's key never changes when
another experiment with the same name is opted in or out. Renaming the experiment's last path
segment does change the key; the old key is pruned on the next refresh.

**Declaring monitored tables.** Monitors are credited to a model only through its inference table
or this tag:

```python
from mlflow import MlflowClient

MlflowClient().set_registered_model_tag(
    "finance.risk_models.pd_classifier", "mrm_monitored_tables",
    "finance.risk_models.pd_scored,finance.risk_models.pd_scored_v2",
)
```

**Excluding a model.**

```python
MlflowClient().set_registered_model_tag("finance.risk_models.scratch_model", "mrm_exclude", "true")
```

The next refresh removes it from the registry.

## Permissions

The identity that runs the jobs needs, on everything in scope:

- `USE CATALOG` and `USE SCHEMA` on scoped catalogs and schemas, and `SELECT` or `BROWSE` on the
  tables and models to be read (including monitored tables and their metric tables);
- `CAN_READ` on the MLflow experiments to harvest;
- `CAN_VIEW` (and `CAN_QUERY` where you want serving details) on serving endpoints.

The identity also needs to create and own the registry and samples schemas (`CREATE SCHEMA` on the
catalog). The app's service principal only receives `USE CATALOG`, `USE SCHEMA` and `SELECT` on the
registry schema.

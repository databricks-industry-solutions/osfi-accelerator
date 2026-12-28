# Configuration

Most configuration is through Databricks Asset Bundle variables, declared in `databricks.yml`. The
jobs receive them as job parameters (notebook widgets). Three other places also hold settings:

- **App environment** (`resources/app.yml`): `MRM_CATALOG`, `MRM_REGISTRY_SCHEMA`,
  `MRM_LLM_ENDPOINT` and `MRM_EVIDENCE_PACKS` come from the variables below; `DATABRICKS_WAREHOUSE_ID` comes from the app's
  warehouse resource. `MRM_LOCAL_DEV`, `MRM_API_DOCS` (`1` serves `/swagger.json` and `/swagger`; off by
  default) and `MRM_LOG_LEVEL` are read by the app but not set by the
  bundle (see [apps/mrm/README.md](../apps/mrm/README.md)).
- **The framework parse agent** (`agents/framework-parser`) is deployed outside the bundle by
  `scripts/deploy_framework_agent.sh <profile> <target> <llm_endpoint>`, which writes its
  `LLM_ENDPOINT`, `LEDGER_PROJECT` and `LEDGER_BRANCH` ([frameworks.md](frameworks.md)).
- **The parse ledger** (optional, off by default): `resources/ledger.yml` defines a Lakebase
  project but is not in the default bundle `include`. To use it, add `- resources/ledger.yml` to
  `include` in `databricks.yml`, deploy, and set `framework_ledger` to
  `osfi-mrm-ledger-<target>`; blank (the default) disables the ledger. The rule pack's tier policy and the risk
  appetite statement are YAML files in the repository ([rule-packs.md](rule-packs.md),
  [risk-appetite.md](risk-appetite.md)).

## Variables

| Variable | Default | When to change |
|---|---|---|
| `catalog` | none (required) | Always set. The catalog in which the registry and sample schemas are created; you need `CREATE SCHEMA` on it |
| `registry_schema` | `mrm_registry` | If the name is taken. Setup refuses to reuse an existing schema it did not create |
| `samples_schema` | `mrm_samples` | If the name is taken, under the same rule as above |
| `discovery_scopes` | `<catalog>.<samples_schema>` | Widen to your catalog(s) or `catalog.schema` entries for a real inventory. Comma-separated |
| `warehouse_id` | Lookup of the warehouse named "Shared Unity Catalog Serverless" | If your workspace has no warehouse with that name, set it on **every** bundle command (deploy, run, destroy, validate). Must be serverless or Pro (Genie requirement) |
| `app_backend` | `warehouse` | Set `lakebase` after selecting an endpoint and completing [migration, caller reads and SP writer grants](lakebase.md) |
| `lakebase_host`, `lakebase_endpoint`, `lakebase_database` | empty | Set the selected Autoscaling host, endpoint resource path and PostgreSQL database; the bundle does not provision them |
| `lakebase_schema` | `mrm_registry` | Dedicated operational schema owned by the synchronization identity |
| `llm_endpoint` | empty (AI features off) | To turn on the optional AI features (pre-validation, rule proposals, framework parsing, the sample agent): the serving endpoint they call. Blank makes each of them stop with an error before any model call; the app answers 503 on its pre-check |
| `evidence_packs` | `<catalog>.<registry_schema>.evidence_packs` | When another system (for example the FINS review app) publishes evidence packs: set its full three-part name (`catalog.schema.name`). The accelerator only reads it. With the default, setup creates an empty placeholder table if nothing of that name exists; a configured source outside the registry schema must exist before setup runs, and app users need `SELECT` on it (the app reads the current hash as the user). See [signoff.md](signoff.md#evidence_packs-read-only) |
| `run_as_service_principal` | none in `prod` (required); a placeholder in `dev`, which does not use it | Always set for `prod`: the application ID of the service principal every job runs as. See [Run as](#run-as) |
| `refresh_schedule` | `0 0 6 * * ?` (daily 06:00 UTC, Quartz cron) | To change the cadence of the refresh job |
| `appetite_emails` | empty | Comma-separated addresses the risk appetite breach alert emails. Empty removes the alert. See [risk-appetite.md](risk-appetite.md) |

`job_parameters` and `lifecycle_job_parameters` forward bundle values to jobs. The lifecycle
examples also accept explicit run parameters; see the [single-model walkthrough](model-lifecycle.md)
and [three model classes](model-classes.md).

## Setting variables

In order of precedence (highest first):

1. Command line, per command: `databricks bundle deploy --var catalog=<cat> --var warehouse_id=<id>`
2. Environment variable: `BUNDLE_VAR_catalog=<cat>` (works for any variable, e.g.
   `BUNDLE_VAR_warehouse_id`)
3. Per target, under `targets.<target>.variables` in `databricks.yml`
4. The default in `databricks.yml`

Variables must be passed consistently: a value used at deploy time must also be passed to `run`,
`destroy` and `validate`, because the bundle resolves them on each command.

## Targets

| Target | Mode | Root path |
|---|---|---|
| `dev` (default) | development | Per-user path chosen by the CLI; resource names are prefixed |
| `prod` | production | `/Workspace/Shared/.bundle/<bundle name>/<target>` |

Select with `-t prod`. The targets set no workspace host or profile: use `-p <profile>` or the
`DATABRICKS_CONFIG_PROFILE` environment variable (see `env.example`).

## Run as

In `prod`, every job runs as a service principal you name, not as the person who deployed:

```bash
databricks bundle deploy -t prod --var catalog=<cat> --var run_as_service_principal=<application id>
```

Without the variable, a `prod` deploy stops with `no value assigned to required variable
run_as_service_principal`. `dev` jobs run as the deployer. `run_as` is set on each job (under
`targets.prod.resources.jobs` in `databricks.yml`) rather than for the whole bundle, because the
CLI refuses a bundle-wide `run_as` other than the deployer for apps and dashboards; the app keeps
its own service principal and the dashboard its owner.

Minimal grants for that service principal (none are created by the bundle):

| Grant | On | Why |
|---|---|---|
| **Service principal: User** role, held by the deployer | The service principal | Needed to deploy jobs that run as it |
| Workspace access entitlement | The workspace | Run serverless jobs |
| Read, and write on the folders the jobs create | The bundle root (`/Workspace/Shared/.bundle/<bundle>/prod`) | Read notebooks and the wheel; create experiment and monitoring folders |
| `CAN_USE` | The SQL warehouse (`warehouse_id`) | Setup creates the Genie space and the appetite alert on it |
| `USE CATALOG`, `CREATE SCHEMA`, `MANAGE` | `catalog` | Setup creates, and then owns, the registry and samples schemas, and grants the app's service principal `USE CATALOG` |
| `USE CATALOG`, `USE SCHEMA`, `SELECT`, `EXECUTE` | Each `discovery_scopes` entry | Harvest tables, monitors and registered models |
| `USE CATALOG`, `USE SCHEMA`, `SELECT` | `system.access.table_lineage`, `system.serving.endpoint_usage`, `system.serving.served_entities` | Lineage and serving evidence |
| `CAN_READ` / `CAN_VIEW` | The governed models' MLflow experiments and serving endpoints | Evaluation and serving evidence |
| Optional: `CAN_QUERY` | `llm_endpoint` | Only for the AI extras |

The sample and lifecycle jobs (optional) also create serving endpoints and monitors, which needs
`CAN_MANAGE` on what they create; teardown deletes them. These grants are derived from the code
paths; they have not been verified on a live workspace.

## Refresh schedule

`mrm_refresh` is deployed with `pause_status: PAUSED`. To run it on a schedule, unpause it in the
Jobs UI, or edit `pause_status` in `resources/refresh.job.yml` and redeploy. Change the cadence with
`refresh_schedule`. You can always run it on demand with
`databricks bundle run mrm_refresh --var catalog=<cat>`.

## Other inputs

- `drop_schemas` (widget of `notebooks/teardown.py`, default `true`): the teardown job always uses
  the default. To keep the schemas, run the teardown notebook interactively with `drop_schemas`
  set to `false`.
- App environment: the bundle sets `MRM_CATALOG`, `MRM_REGISTRY_SCHEMA` and the warehouse resource
  plus the selected Lakebase settings for the app; see [app configuration](../apps/mrm/README.md).
- Lakebase synchronization runs explicitly after evidence refreshes and decision entry. Configure
  its schedule and failure monitoring in your orchestration environment. UC approval functions
  see new Lakebase decisions after synchronization; see [freshness and ownership](lakebase.md).

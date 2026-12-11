# Configuration

All configuration is through Databricks Asset Bundle variables, declared in `databricks.yml`. The
jobs receive them as job parameters (notebook widgets).

## Variables

| Variable | Default | When to change |
|---|---|---|
| `catalog` | none (required) | Always set. The catalog in which the registry and sample schemas are created; you need `CREATE SCHEMA` on it |
| `registry_schema` | `mrm_registry` | If the name is taken. Setup refuses to reuse an existing schema it did not create |
| `samples_schema` | `mrm_samples` | If the name is taken, under the same rule as above |
| `discovery_scopes` | `<catalog>.<samples_schema>` | Widen to your catalog(s) or `catalog.schema` entries for a real inventory. Comma-separated |
| `warehouse_id` | Lookup of the warehouse named "Shared Unity Catalog Serverless" | If your workspace has no warehouse with that name, set it on **every** bundle command (deploy, run, destroy, validate). Must be serverless or Pro (Genie requirement) |
| `app_backend` | `warehouse` | Set `lakebase` after selecting an endpoint and completing [migration and caller grants](lakebase.md) |
| `lakebase_host`, `lakebase_endpoint`, `lakebase_database` | empty | Set the selected Autoscaling host, endpoint resource path and PostgreSQL database; the bundle does not provision them |
| `lakebase_schema` | `mrm_registry` | Dedicated operational schema owned by the synchronization identity |
| `llm_endpoint` | `databricks-claude-sonnet-4-6` | If that foundation model endpoint is unavailable in your workspace |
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

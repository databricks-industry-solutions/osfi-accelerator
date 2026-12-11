# Fast operational registry with Lakebase

The app supports `MRM_BACKEND=lakebase` for direct pooled PostgreSQL reads and interactive
sign-off, exemption, remediation and board-report writes. Ordinary registry pages no longer
submit warehouse queries. SQL warehouse mode remains available during migration. Lakebase uses
Autoscaling projects and `databricks postgres`, never the retired provisioned database API.

## Data ownership and freshness

Unity Catalog owns harvested inventory, evaluations, findings, guidelines and monitoring evidence.
Lakebase owns interactive decisions. `mrm_app.lakebase_sync` exports local decisions to UC using an
idempotent decision-ID MERGE, imports evidence, merges historical UC decisions without replacing
local decisions, and publishes one atomic PostgreSQL transaction. Live PostgreSQL views recompute
sign-off state and remediation blocking immediately after a decision; no warehouse refresh or
app restart intervenes. A failed publication rolls back PostgreSQL; retrying the UC export does
not duplicate decisions. An advisory lock serializes sync workers per schema.

Run synchronization after each completed registry refresh and guideline/rule load. Until the next
sync, the app shows the last published harvested evidence, and UC dashboards/Genie/deployment
functions do not see new Lakebase decisions. Do not use UC `is_approved` for immediate deployment
gates until synchronization completes. This implementation provides an explicit sync command,
not a continuous replication service. Schedule it in the institution's orchestration environment;
monitor failures there. Never attach a read-only synced-table destination as the decision table.

## Select infrastructure and authorize callers

1. Choose a Databricks CLI profile explicitly. List projects with
   `databricks postgres list-projects --profile <profile>` and select a project, branch, endpoint,
   database and a dedicated schema. Consult `databricks postgres --help` and the relevant
   subcommand help for the installed CLI. Provisioning does not occur on app startup.
2. Use the selected endpoint's host, endpoint resource path and PostgreSQL database name.
   Select an administrator/sync identity to own the dedicated schema. Grant it UC read access and
   `MODIFY` on UC `signoff_decisions`. Keep the sync identity outside ordinary app access.
3. Enable app user authorization for `postgres` (database credential generation) and
   `iam.current-user:read` (verified identity), as well as existing SQL/Genie/files/serving scopes.
   The bundle requests these scopes. Workspace policy may require administrator approval.
4. Create a Lakebase OAuth login role for **each caller** using the Lakebase Roles UI or the
   supported role-management API. Match the verified Databricks username exactly. Grant each
   caller connection access to the selected endpoint/database and PostgreSQL schema usage and
   SELECT on registry tables/views. Grant authorized reviewers/approvers **INSERT only** on
   `signoff_decisions`. No ordinary caller needs CREATE, UPDATE, DELETE or TRUNCATE.
   Restrict table access or apply PostgreSQL row security where institution policy requires it.
   Unity Catalog grants do not transfer automatically to PostgreSQL. The app fails closed when
   a role, endpoint permission or table grant is missing.

The application resolves `current_user.me()` with the forwarded credential, generates a database
credential with that caller's SDK client, and logs into PostgreSQL as that caller. PostgreSQL
`current_user` supplies `decided_by`; the app never trusts forwarded email for an audit identity.
It does not use the auto-injected service-principal `PGUSER`. Account-group checks on decision
submission still use the caller's native warehouse `is_account_group_member` function. Genie and
volume/model APIs also remain Databricks-native. Lakebase mode requires a forwarded user token;
`MRM_LOCAL_DEV=1` alone cannot bypass this requirement.

## Migrate and deploy

Install dependencies in the repository environment without replacing an existing lock file:

```bash
uv pip install -e '.[lakebase]'
```

Set the following values in the sync process environment (no passwords or tokens):

```bash
MRM_BACKEND=lakebase
MRM_CATALOG=<catalog>
MRM_REGISTRY_SCHEMA=<uc_registry_schema>
DATABRICKS_WAREHOUSE_ID=<warehouse_id>
PGHOST=<selected_endpoint_host>
PGDATABASE=<selected_postgres_database>
LAKEBASE_ENDPOINT=projects/<project>/branches/<branch>/endpoints/<endpoint>
MRM_LAKEBASE_SCHEMA=<dedicated_schema>
```

Run from the repository root with its environment active:

```bash
PYTHONPATH=src:apps/mrm python -m mrm_app.lakebase_sync --profile <profile>
```

The command creates the dedicated schema, tables, live views and indexes, then prints published
row counts. It does not drop existing objects or erase local decisions. A schema type change
requires an explicit migration before re-running sync; mismatched columns abort publication.
Grant caller privileges after this initial run. Keep a database backup before any upgrade.

Deploy the existing bundle with `--profile <profile>` and these explicit variables:
`app_backend=lakebase`, `lakebase_host`, `lakebase_endpoint`, `lakebase_database`, `lakebase_schema`,
plus the existing catalog/warehouse variables. These values identify an existing selected
endpoint; the bundle does not create or silently select a database. Preserve the selected
endpoint's access grants separately. No app resource attachment can substitute for the caller
roles required by this authorization model.

Validate `/api/health/whoami` reports `backend: lakebase`. Open a model, record an independent
review and approval with separate authorized users, and confirm the sign-off queue updates
immediately. Run sync and confirm the same decision IDs appear in UC. Check ordinary registry
page reads generate no warehouse statement executions. Measure cold/warm page latency in the
target workspace; local PostgreSQL tests do not establish a cloud latency SLA.

Each process keeps at most 32 caller credential pools with two connections each. Tokens never
appear in logs or result caches. New physical connections mint fresh database credentials;
pools recycle connections after 30 minutes and validate stale connections. A rotated forwarded
token gets a separate pool, and least-recently-used eviction closes old pools. The bounded pool
can reject excess work rather than consume unbounded connections; size app workers/endpoint
capacity for the expected concurrent user count.

To roll back, synchronize outstanding decisions to UC first, then deploy `app_backend=warehouse`.
Do not delete Lakebase until exports and retention requirements pass review.

## Local integration checks

```bash
MRM_TEST_POSTGRES_DSN='host=<local_socket> dbname=postgres' \
  python -m pytest tests/unit/app/test_lakebase.py
```

The tests execute the complete fixed app SQL surface against PostgreSQL and check live approval
and remediation behavior. They skip database checks when no test DSN exists. TLS/OAuth, actual
Lakebase roles and endpoint permissions require selected-workspace verification.

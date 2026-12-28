# Fast operational registry with Lakebase

The app supports `MRM_BACKEND=lakebase` for direct pooled PostgreSQL reads and interactive
sign-off, exemption, remediation and board-report writes. Ordinary registry pages no longer
submit warehouse queries. SQL warehouse mode remains available during migration. Lakebase uses
Autoscaling projects and `databricks postgres`, never the retired provisioned database API.

## Data ownership and freshness

Unity Catalog owns harvested inventory, evaluations, findings, guidelines and monitoring evidence.
Lakebase owns interactive review requests, decisions, conditions and control attestations. `mrm_app.lakebase_sync` exports local workflow records to UC using
idempotent key-based MERGEs, imports evidence, merges historical UC decisions without replacing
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
   `MODIFY` on the UC operational tables exported by sync. Keep the sync identity outside ordinary app access.
3. Enable app user authorization for `postgres` (database credential generation) and
   `iam.current-user:read` (verified identity), as well as SQL/Genie/files/serving scopes.
   Workspace policy may require administrator approval.
4. Create a Lakebase OAuth login role for each caller, matching the verified Databricks username.
   Grant connection access, schema usage and SELECT on the required registry tables/views.
   People and groups receive no INSERT, UPDATE, DELETE, TRUNCATE or schema CREATE privilege.
5. Create the app service principal's PostgreSQL role separately. Grant schema usage and the
   writes required by the app on `signoff_submissions`, `signoff_decisions`,
   `signoff_conditions`, `signoff_conditions_met` and `control_attestations`: INSERT and SELECT
   only (mark-met is an inserted row). Keep schema ownership and sync privileges with the administrator/sync identity.
   Revoke inherited write privileges from people. UC grants do not transfer to PostgreSQL.

Contract 0.3 integration replaces the earlier caller-write implementation. Reads use the caller's
PostgreSQL connection; account-group checks remain native warehouse checks with that user's token.
The app verifies the proxy identity header against the authenticated caller before writing and
records that user as `submitted_by`, `decided_by`, `met_by` or `attested_by`, with
`identity_source = 'app_proxy_header'` and `source_system = 'mrm_app'`. The service principal is the
storage writer, not the human audit actor. Decision and condition writes use the integrated
transactional workflow; an incomplete condition set must never become an effective approval.
Genie and volume/model APIs remain Databricks-native. Lakebase requires a forwarded user token;
`MRM_LOCAL_DEV=1` alone cannot bypass it.

Before enabling Lakebase on an existing installation, deploy the SP writer and workflow
transaction integration together with the additive sync migration described below. Verify the
five operational tables (`signoff_submissions`, `signoff_decisions`, `signoff_conditions`,
`signoff_conditions_met`, `control_attestations`), trusted review submissions, condition verification and control
attestations end to end. Do not grant caller writes to work around an incomplete upgrade.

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
row counts. It does not drop existing objects or erase local decisions. The additive migration adds missing contract columns and operational tables while retaining
local workflow history. It must preserve existing decisions, conditions, submissions and
attestations; UC imports must not overwrite newer local workflow updates. Incompatible type
changes require an explicit migration and must abort publication rather than dropping data.
Grant caller read privileges and the separate SP writer privileges after initial sync. Keep a
database backup before any upgrade and verify the migration on a representative copy.

Deploy the existing bundle with `--profile <profile>` and these explicit variables:
`app_backend=lakebase`, `lakebase_host`, `lakebase_endpoint`, `lakebase_database`, `lakebase_schema`,
plus the existing catalog/warehouse variables. These values identify an existing selected
endpoint; the bundle does not create or silently select a database. Preserve the selected
endpoint's access grants separately. No app resource attachment substitutes for the caller read roles and SP writer privileges.

Validate `/api/health/whoami` reports `backend: lakebase`. Open a model, submit a review request as the owner/developer, record an independent
review and approval with separate authorized users, and confirm the sign-off queue updates
immediately. Run sync and confirm the same submission, decision, condition and attestation IDs appear in UC.
Verify caller-role direct writes fail, missing review requests are refused, condition mark-met
is guarded, and missing or changed canonical pack hashes block UC `is_approved()`.
Passing lifecycle evaluations alone must not open that gate. Check ordinary registry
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

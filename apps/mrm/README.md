# MRM Registry app

A small Flask app over the accelerator's registry tables. The bundle deploys it as
`mrm-registry-<target>` (see `resources/app.yml`).

| Page | What it shows |
|---|---|
| Walkthrough | One model from training and registration through evaluation, independent approval, serving and monitoring; starts without loading registry tables |
| Overview | Key figures and the model inventory, with risk tier, worst gap severity and sign-off state; retired models |
| Model | One model's evidence pack: identity, historical evaluations, sign-off, findings, lineage and monitoring. Print it to PDF. Reviewers and approvers record decisions here |
| Coverage | Rule packs by guideline and requirement, models failing each rule, agent-proposed rule candidates |
| Sign-off | The sign-off queue by state |
| Ask MRM | Genie over the registry tables |

The REST API is under `/api`. Swagger UI is at `/swagger`.

Start with the [single-model lifecycle](../../docs/model-lifecycle.md). The app's Walkthrough
explains the stages; the `mrm_model_lifecycle` job executes training, gated serving and monitoring
as separate runs. The E-23 reference remains a standalone document under `docs/`.

## Authentication

Databricks Apps forwards the signed-in user's token in `X-Forwarded-Access-Token` with the
scopes declared in `resources/app.yml`. Warehouse mode uses each caller's Unity Catalog grants
for registry access. Lakebase mode connects as each caller's PostgreSQL role and uses PostgreSQL
grants. Both modes retain native warehouse account-group checks when a person submits a
decision. Ask MRM needs `CAN_RUN` on the Genie space and access to its UC tables. A deployed app
rejects requests without a forwarded token.

Reviewers and approvers append decisions to `signoff_decisions`. The app also records exemptions,
appetite remediation plans and board-report decisions there. Warehouse mode requires `MODIFY`
on the table; Lakebase mode requires `INSERT` on its operational copy. The app enforces
separation of duties. See [sign-off](../../docs/signoff.md) and
[Lakebase permissions and synchronization](../../docs/lakebase.md). The app leaves source
models, experiments and endpoints to the separate lifecycle jobs.

## Configuration

Set by the bundle as environment variables:

| Variable | Meaning |
|---|---|
| `DATABRICKS_WAREHOUSE_ID` | SQL warehouse (from the `sql-warehouse` app resource) |
| `MRM_CATALOG` | Catalog of the registry |
| `MRM_REGISTRY_SCHEMA` | Registry schema (default `mrm_registry`) |
| `MRM_BACKEND` | `warehouse` during migration, or `lakebase` after endpoint and role setup |
| `PGHOST`, `PGDATABASE`, `LAKEBASE_ENDPOINT`, `MRM_LAKEBASE_SCHEMA` | Explicitly selected Lakebase connection and schema; see the migration guide |

The Genie space id is read from the registry schema property `osfi_mrm.genie_space_id`, which the
setup job writes.

## Run locally

```bash
uv pip install -r requirements.txt
export DATABRICKS_WAREHOUSE_ID=<warehouse-id> MRM_CATALOG=<catalog> MRM_LOCAL_DEV=1
gunicorn mrm_app.wsgi:app -b 127.0.0.1:8080 --worker-class gthread --threads 8
```

In warehouse mode, `MRM_LOCAL_DEV=1` uses the explicitly selected SDK profile or local credentials
because no forwarded user token exists off-platform. Set `DATABRICKS_CONFIG_PROFILE` explicitly
for local development. Lakebase mode still requires a forwarded caller token. Never enable
local development mode on a deployed app.

Tests: `uv run pytest tests/unit/app` from the repository root.

## Lakebase operational backend

Use the [Lakebase migration guide](../../docs/lakebase.md) to select an Autoscaling endpoint,
create caller roles, publish registry evidence and enable `app_backend=lakebase`. The app then
reads and writes through caller-specific PostgreSQL pools; the guide describes two-way decision
synchronization, access grants, freshness and rollback.

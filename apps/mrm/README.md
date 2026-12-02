# MRM Registry app

A small Flask app over the accelerator's registry tables. The bundle deploys it as
`mrm-registry-<target>` (see `resources/app.yml`).

| Page | What it shows |
|---|---|
| Overview | Key figures and the model inventory, with risk tier, worst gap severity and sign-off state; retired models |
| Model | One model's evidence pack: inventory, sign-off, findings, lineage, monitoring. Print it to PDF. Reviewers and approvers record decisions here |
| Coverage | Rule packs by guideline and requirement, models failing each rule, agent-proposed rule candidates |
| Sign-off | The sign-off queue by state |
| Ask MRM | Genie over the registry tables |

The REST API is under `/api`. Swagger UI is at `/swagger`.

## Authentication

Every request runs **on behalf of the signed-in user**. Databricks Apps forwards the user's token
(`X-Forwarded-Access-Token`) with the scopes in `user_api_scopes` (`sql`, `dashboards.genie`). Each
viewer needs `CAN_USE` on the SQL warehouse, `USE CATALOG` / `USE SCHEMA` / `SELECT` on the registry
schema, and `CAN_RUN` on the Genie space. A request without a forwarded token is rejected.

The app reads only, with one exception: **Record a decision** on the Model page appends a row to
`signoff_decisions` (`POST /api/signoff/decisions`), as the signed-in user. Unity Catalog grants
decide who can write (grant `MODIFY` on that table to the review and approval groups), and the app
enforces separation of duties. See [docs/signoff.md](../../docs/signoff.md). The app never writes
to source models, experiments or endpoints.

## Configuration

Set by the bundle as environment variables:

| Variable | Meaning |
|---|---|
| `DATABRICKS_WAREHOUSE_ID` | SQL warehouse (from the `sql-warehouse` app resource) |
| `MRM_CATALOG` | Catalog of the registry |
| `MRM_REGISTRY_SCHEMA` | Registry schema (default `mrm_registry`) |

The Genie space id is read from the registry schema property `osfi_mrm.genie_space_id`, which the
setup job writes.

## Run locally

```bash
uv pip install -r requirements.txt
export DATABRICKS_WAREHOUSE_ID=<warehouse-id> MRM_CATALOG=<catalog> MRM_LOCAL_DEV=1
gunicorn mrm_app.wsgi:app -b 127.0.0.1:8080 --worker-class gthread --threads 8
```

`MRM_LOCAL_DEV=1` uses your ambient SDK auth (a CLI profile or `DATABRICKS_HOST` /
`DATABRICKS_TOKEN`) because there is no forwarded user token off-platform. Never set it on a
deployed app.

Tests: `uv run pytest tests/unit/app` from the repository root.

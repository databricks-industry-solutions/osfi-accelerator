# MRM Registry app

A small Flask app over the accelerator's registry tables. The bundle deploys it as
`mrm-registry-<target>` (see `resources/app.yml`).

The navigation (`mrm_app/static/index.html`):

| Page | What it shows |
|---|---|
| Walkthrough | One model from training and registration through evaluation, independent approval, serving and monitoring; starts without loading registry tables |
| Overview | Key figures and the model inventory, with risk tier, worst gap severity and sign-off state; models not in the inventory (with **Approve exemption**); retired models |
| Model (from the Overview) | One model's evidence pack: documentation, historical evaluations, notebook, lineage, inventory and E-23 Appendix 1 record, model users, findings, monitoring, controls (with **Attest**), sign-off and conditions (with **Record a decision** and **Mark met**), and pre-validation. **Evidence pack (print / PDF)** prints it |
| Frameworks | Readiness per framework map, across models or for one model, requirement by requirement |
| Coverage | Rule packs by guideline and requirement, models failing each rule, agent-proposed rule candidates |
| Sign-off | The sign-off queue by state |
| Guidelines | The guideline catalog and which guidelines are loaded |
| Risk appetite | Limits against actuals, mode and trend (with **Record remediation**); board reports (with **Record approved board pack**) |
| Ask MRM | Genie over the registry tables |

The REST API is under `/api`. Its description (`/swagger.json`) and the Swagger UI (`/swagger`)
are off by default; set `MRM_API_DOCS=1` in the app environment (for example in local
development) to serve them.

Start with the [single-model lifecycle](../../docs/model-lifecycle.md). The app's Walkthrough
explains the stages; the `mrm_model_lifecycle` job executes training, gated serving and monitoring
as separate runs. The E-23 reference remains a standalone document under `docs/`.

## Authentication

Every read and every check runs **on behalf of the signed-in user**; sign-off writes then run with
the app's service principal (see [Writes](#writes)). Databricks Apps forwards the user's token
(`X-Forwarded-Access-Token`) with the scopes in `user_api_scopes` (`resources/app.yml`): `sql`,
`dashboards.genie`, `serving.serving-endpoints` (on-demand pre-validation) and `files.files`
(guideline page images for citations). Each viewer needs `CAN_USE` on the app and the SQL
warehouse, `USE CATALOG` / `USE SCHEMA` / `SELECT` on the registry schema, and `CAN_RUN` on the
Genie space. A request without a forwarded token is rejected. Per-role grants are in
[docs/L300-security-and-data-flows.md](../../docs/L300-security-and-data-flows.md#grants-per-role).

## Writes

The app writes only to its own registry tables:

| Action | API | Table |
|---|---|---|
| **Request review** (model owner or developer) | `POST /api/signoff/submissions` | `signoff_submissions` |
| **Record a decision** (reviewer, approver, security; needs a review request for the version) | `POST /api/signoff/decisions` | `signoff_decisions`; an approver's conditions also go to `signoff_conditions` |
| **Mark met** on a condition | `POST /api/signoff/conditions/met` | `signoff_conditions_met` (one appended row; the condition row is never changed) |
| **Approve exemption** | `POST /api/signoff/exemptions` | `signoff_decisions` |
| **Record remediation** | `POST /api/appetite/remediations` | `signoff_decisions` |
| **Record approved board pack** | `POST /api/appetite/board-reports` | `signoff_decisions` |
| **Attest** a control | `POST /api/frameworks/attestations` | `control_attestations` |

**Every write above** follows the sign-off data contract 0.3, rule 6 (one point of
modification):

1. The app reads the user from the proxy header `X-Forwarded-Email` (else `X-Forwarded-User`) and
   checks it against `current_user()` on the user's forwarded token. A missing header is `401`; a
   different identity is `403`. Nothing is written.
2. Every check (inventory, history, owner / developer / submitter / reviewer independence,
   tier-policy and committee group membership, security attestation, appetite block, evidence
   hash) runs with the user's token.
3. Only then does the parameterized `INSERT` run with
   the app's service principal (the SDK's default credentials) on the configured backend (warehouse or the integrated Lakebase writer).
   `submitted_by` / `decided_by` / `met_by` / `attested_by` is the verified user (a decision's
   `submitted_by` is the requester of the latest review request for its version), `identity_source` is
   `app_proxy_header` and `source_system` is `mrm_app`. The request body cannot set any of them.
   A decision's condition rows are written before the decision row, so a failure never leaves a
   `condition` approval without its conditions. **Mark met** answers `409` if the condition was
   already met (another request marked it first).

The setup job grants the service principal `SELECT, MODIFY` on `signoff_decisions`,
`signoff_conditions`, `signoff_conditions_met`, `signoff_submissions` and `control_attestations`. People hold `SELECT` only: revoke direct and
inherited `MODIFY` from people and groups, so the app is the one point of modification. See
[docs/signoff.md](../../docs/signoff.md#who-can-write-the-decision-tables). The app never writes to
source models, experiments or endpoints.

## Configuration

Set by the bundle as environment variables:

| Variable | Meaning |
|---|---|
| `DATABRICKS_WAREHOUSE_ID` | SQL warehouse (from the `sql-warehouse` app resource) |
| `MRM_CATALOG` | Catalog of the registry |
| `MRM_REGISTRY_SCHEMA` | Registry schema (default `mrm_registry`) |
| `MRM_BACKEND` | `warehouse` during migration, or `lakebase` after endpoint and role setup |
| `PGHOST`, `PGDATABASE`, `LAKEBASE_ENDPOINT`, `MRM_LAKEBASE_SCHEMA` | Explicitly selected Lakebase connection and schema; see the migration guide |
| `MRM_LLM_ENDPOINT` | Foundation model endpoint for on-demand pre-validation (bundle `llm_endpoint`) |
| `MRM_EVIDENCE_PACKS` | The `evidence_packs` source, `catalog.schema.name`, read only (bundle `evidence_packs`; blank means `<catalog>.<schema>.evidence_packs`) |

Read by the app but not set by the bundle: `MRM_LOCAL_DEV` (see below), `MRM_API_DOCS` (`1` serves
`/swagger.json` and `/swagger`; off by default) and `MRM_LOG_LEVEL`
(default `INFO`).

The Genie space id is read from the registry schema property `osfi_mrm.genie_space_id`, which the
setup job writes. The app resolves it on the first Ask request that finds it and caches it.

## Run locally

```bash
uv pip install -r requirements.txt
export DATABRICKS_WAREHOUSE_ID=<warehouse-id> MRM_CATALOG=<catalog> MRM_LOCAL_DEV=1
gunicorn mrm_app.wsgi:app -b 127.0.0.1:8080 --worker-class gthread --threads 8
```

`MRM_LOCAL_DEV=1` uses your ambient SDK auth (a CLI profile or `DATABRICKS_HOST` /
`DATABRICKS_TOKEN`) because there is no forwarded user token off-platform. Reads and sign-off writes
then use the same ambient identity, recorded with `identity_source = 'current_user'`. The app
refuses local-dev mode in the Databricks Apps runtime (`DATABRICKS_APP_NAME` or
`DATABRICKS_APP_PORT` set): startup fails with a settings error, and each request without a
forwarded token is refused with `401` even if `MRM_LOCAL_DEV=1`.

Lakebase still requires a forwarded caller token; local-dev mode alone does not enable it.
Select `DATABRICKS_CONFIG_PROFILE` explicitly for off-platform development.

Tests: `uv run pytest tests/unit/app` from the repository root.

## Lakebase operational backend

Use the [Lakebase migration guide](../../docs/lakebase.md) to select an Autoscaling endpoint,
create caller read roles and the service-principal writer role, publish registry evidence and
enable `app_backend=lakebase` after the contract 0.3 integration checks pass; the guide describes two-way decision
synchronization, access grants, freshness and rollback.

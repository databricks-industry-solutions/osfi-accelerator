# MRM Registry app

A small Flask app over the accelerator's registry tables. The bundle deploys it as
`mrm-registry-<target>` (see `resources/app.yml`).

The navigation (`mrm_app/static/index.html`):

| Page | What it shows |
|---|---|
| Overview | Key figures and the model inventory, with risk tier, worst gap severity and sign-off state; models not in the inventory (with **Approve exemption**); retired models |
| Model (from the Overview) | One model's evidence pack: documentation, notebook, lineage, inventory and E-23 Appendix 1 record, model users, findings, monitoring, controls (with **Attest**), sign-off and conditions (with **Record a decision** and **Mark met**), and pre-validation. **Evidence pack (print / PDF)** prints it |
| Frameworks | Readiness per framework map, across models or for one model, requirement by requirement |
| Coverage | Rule packs by guideline and requirement, models failing each rule, agent-proposed rule candidates |
| Sign-off | The sign-off queue by state |
| Guidelines | The guideline catalog and which guidelines are loaded |
| Risk appetite | Limits against actuals, mode and trend (with **Record remediation**); board reports (with **Record approved board pack**) |
| Ask MRM | Genie over the registry tables |
| E-23 guide | The interactive E-23 guide (`static/e23-guide.html`), in a new tab |

The REST API is under `/api`. Swagger UI is at `/swagger`.

## Authentication

Every request runs **on behalf of the signed-in user**. Databricks Apps forwards the user's token
(`X-Forwarded-Access-Token`) with the scopes in `user_api_scopes` (`resources/app.yml`): `sql`,
`dashboards.genie`, `serving.serving-endpoints` (on-demand pre-validation) and `files.files`
(guideline page images for citations). Each viewer needs `CAN_USE` on the app and the SQL
warehouse, `USE CATALOG` / `USE SCHEMA` / `SELECT` on the registry schema, and `CAN_RUN` on the
Genie space. A request without a forwarded token is rejected. Per-role grants are in
[docs/L300-security-and-data-flows.md](../../docs/L300-security-and-data-flows.md#grants-per-role).

## Writes

The app writes only to its own registry tables, as the signed-in user, with `decided_by` /
`attested_by` taken from `current_user()`:

| Action | API | Table |
|---|---|---|
| **Record a decision** (reviewer, approver, security) | `POST /api/signoff/decisions` | `signoff_decisions`; an approver's conditions also go to `signoff_conditions` |
| **Mark met** on a condition | `POST /api/signoff/conditions/met` | `signoff_conditions` (one `UPDATE`, once) |
| **Approve exemption** | `POST /api/signoff/exemptions` | `signoff_decisions` |
| **Record remediation** | `POST /api/appetite/remediations` | `signoff_decisions` |
| **Record approved board pack** | `POST /api/appetite/board-reports` | `signoff_decisions` |
| **Attest** a control | `POST /api/frameworks/attestations` | `control_attestations` |

Unity Catalog grants decide who can write (grant `MODIFY` on these tables to the deciding groups
only), and the app enforces separation of duties before it writes. Append-only is the app's
behaviour, not a storage control: anyone with `MODIFY` can change rows directly. See
[docs/signoff.md](../../docs/signoff.md). The app never writes to source models, experiments or
endpoints.

## Configuration

Set by the bundle as environment variables:

| Variable | Meaning |
|---|---|
| `DATABRICKS_WAREHOUSE_ID` | SQL warehouse (from the `sql-warehouse` app resource) |
| `MRM_CATALOG` | Catalog of the registry |
| `MRM_REGISTRY_SCHEMA` | Registry schema (default `mrm_registry`) |
| `MRM_LLM_ENDPOINT` | Foundation model endpoint for on-demand pre-validation (bundle `llm_endpoint`) |

Read by the app but not set by the bundle: `MRM_LOCAL_DEV` (see below) and `MRM_LOG_LEVEL`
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
`DATABRICKS_TOKEN`) because there is no forwarded user token off-platform. Never set it on a
deployed app.

Tests: `uv run pytest tests/unit/app` from the repository root.

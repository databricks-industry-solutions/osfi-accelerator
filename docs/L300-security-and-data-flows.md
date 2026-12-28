# Security and data flows

*A handout for security reviewers and developers. It describes what the accelerator does as
shipped; your deployment choices (grants, endpoints, networking) decide the rest.*

## Trust boundaries

| Boundary | What crosses it |
|---|---|
| Browser ↔ app | The signed-in user's session. Databricks Apps authenticates the user and forwards a scoped token to the app. The browser also fetches a web font and a Markdown library from public CDNs (see [Browser](#browser)) |
| App ↔ workspace APIs | SQL statements on the warehouse, Genie, Model Serving and the Files API, all with the **user's** token |
| Jobs ↔ workspace | The refresh, setup and optional jobs read Unity Catalog, MLflow, Model Serving, monitors and system tables, and write the registry schema. In `prod` every job runs as the service principal named by `run_as_service_principal` (required; [configuration.md](configuration.md#run-as) lists its grants); in `dev` jobs run as the identity that deployed the bundle |
| Workspace ↔ foundation model endpoint | Prompts built from guideline text and registry content (see [LLM usage](#llm-usage)) |
| Workspace ↔ Lakebase | The framework parse ledger: parse results and raw model responses |
| Workspace ↔ email | SQL alert emails for appetite breaches and decommission notices, to addresses you configure |

## Identity model

- **On behalf of the user.** Workspace data reads, checks and inference calls use the forwarded
  user token: the app builds a `WorkspaceClient` from the token Databricks Apps forwards in
  `X-Forwarded-Access-Token` (`apps/mrm/mrm_app/auth.py`), so warehouse queries, Genie, serving
  calls and file reads run with that user's Unity Catalog grants. Without that token, these
  operations return 401 unless local-development mode (`MRM_LOCAL_DEV=1`) is enabled off-platform.
  Local-dev mode is refused in the Databricks Apps runtime (`DATABRICKS_APP_NAME` or
  `DATABRICKS_APP_PORT` set): startup fails, and every request ignores the flag, so a deployed
  app never falls back to ambient credentials or skips the proxy identity check. The health endpoint (`/api/health/whoami`) reports configuration and
  authentication metadata without making a workspace call. Tokens are not logged or returned.
- **Sign-off writes use the app service principal (sign-off data contract 0.3, rule 6).**
  Review requests, decisions, **Mark met**, exemptions, remediation plans, board-pack approvals
  and control attestations are checked with the user's token, then written with the app's service principal
  (the SDK's default credentials). `decided_by` / `met_by` / `attested_by`, and the
  `submitted_by` of a review request, is the user in the proxy header `X-Forwarded-Email` (else
  `X-Forwarded-User`), accepted only when it equals `current_user()` on the user's token (`401` if
  missing, `403` if different), and recorded with `identity_source = 'app_proxy_header'`. The
  request body cannot set it. A decision's `submitted_by` is not the current caller: it is the
  requester of the latest `signoff_submissions` row for that exact model version (by
  `submitted_at`, then `submission_id`), and a decision with no review request is refused with
  `409` ([signoff.md](signoff.md#flow)). Group checks use `is_account_group_member()` as the user.
- **The app service principal.** The bundle gives it `CAN_USE` on the SQL warehouse (the app
  resource in `resources/app.yml`). Setup grants it `USE CATALOG`, `USE SCHEMA` and `SELECT` on the
  registry schema, `SELECT, MODIFY` on `signoff_decisions`, `signoff_conditions`, `signoff_conditions_met`,
  `signoff_submissions` and `control_attestations` (`src/osfi_mrm/registry/setup.py`) and `CAN_RUN` on the Genie space
  (`src/osfi_mrm/registry/genie.py`). Setup grants **nothing to users or groups**: you grant
  viewers, reviewers and approvers yourself (table below). The service principal's client is
  built only for a write, after every check has passed.

### OAuth scopes (`resources/app.yml`)

| Scope | Used for |
|---|---|
| `sql` | Registry and guideline-corpus queries, checks and control attestations on the SQL warehouse (sign-off writes use the app's own credentials) |
| `dashboards.genie` | The Ask MRM page (Genie conversations) |
| `serving.serving-endpoints` | On-demand pre-validation (foundation model calls) |
| `files.files` | Reading guideline page images from the `guidelines` volume to highlight citations |

## Grants per role

Setup creates none of these. "Registry" means `<catalog>.<registry_schema>` (default
`mrm_registry`).

| Grant | Viewer | Reviewer / approver / security | Committee | Notes |
|---|---|---|---|---|
| App `CAN_USE` | ✓ | ✓ | ✓ | To open the app |
| Warehouse `CAN_USE` | ✓ | ✓ | ✓ | Every query runs on it as the user |
| `USE CATALOG`, `USE SCHEMA`, `SELECT` on the registry | ✓ | ✓ | ✓ | Grants read of everything in the registry, including harvested notebook source (see below) |
| `MODIFY` on `signoff_decisions`, `signoff_conditions`, `signoff_conditions_met`, `signoff_submissions`, `control_attestations` | ✗ | ✗ | ✗ | **Nobody.** Only the app service principal holds it (setup grants it). Revoke direct and inherited `MODIFY` and `ALL PRIVILEGES` from people and groups ([signoff.md](signoff.md#who-can-write-the-decision-tables)) |
| Genie space `CAN_RUN` | ✓ |  ✓ | ✓ | Ask MRM |
| Dashboard `CAN_VIEW` | ✓ | | ✓ | The "MRM executive" dashboard; `resources/dashboard.yml` sets no permissions |
| Endpoint `CAN_QUERY` on `llm_endpoint` | | ✓ (optional) | | On-demand pre-validation from the Model page |
| `READ VOLUME` on the `guidelines` volume | ✓ (optional) | ✓ (optional) | | Highlighted citation images; `SELECT` on the schema does not include it |
| Optional: Genie One skills | ✓ (skill users) | ✓ (skill users) | ✓ (skill users) | `EXECUTE` on the registry functions each skill calls: `mrm-board-pack` calls `board_summary()`, `appetite_summary()` and `material_changes(DATE)`; `mrm-security-assessment` calls `security_evidence(STRING)` and `get_signoff(STRING)` (`skills/*/SKILL.md`, `src/osfi_mrm/registry/functions.py`). Also `USE CATALOG` / `USE SCHEMA` on the registry and `CAN_USE` on the warehouse the skill runs on. Setup does not grant `EXECUTE` (`src/osfi_mrm/registry/setup.py`) |

Approval authority can be narrowed further in code: a tier policy's `reviewer_group` /
`approver_group` (in the rule pack) and the appetite statement's `committee_group` are checked
with `is_account_group_member()` as the user before a write. In the shipped samples they are all
`null`, so **any user who can open the app can record a sign-off decision** (independence rules
still apply). In a pilot, set those groups, or restrict app `CAN_USE` to the deciding groups.

## App write paths

All writes go to the registry schema (`apps/mrm/mrm_app/queries.py`, `signoff.py`,
`frameworks.py`, `routes.py`). Every write is checked as the signed-in user and written by the
app service principal, with `decided_by` / `met_by` / `attested_by` from the verified proxy
identity. A decision's condition rows are inserted before the decision row: a condition row with
no decision is inert, so a failed write never exposes a `condition` approval without its
conditions. **Mark met** answers `409` when the condition was already marked met.

| UI action | API | Statement | Written by | Table |
|---|---|---|---|---|
| **Request review** (model owner or developer) | `POST /api/signoff/submissions` | `INSERT` | app service principal | `signoff_submissions` |
| **Record a decision** (reviewer, approver, security) | `POST /api/signoff/decisions` | `INSERT` | app service principal | `signoff_decisions` |
| … an approver's conditions | same call | `INSERT` | app service principal | `signoff_conditions` |
| **Mark met** on a condition | `POST /api/signoff/conditions/met` | `INSERT` (one row with `met_at`, `met_by`, `met_note`; skipped if already met; the first valid event counts, see [signoff.md](signoff.md#data-contract)) | app service principal | `signoff_conditions_met` |
| **Approve exemption** (Overview) | `POST /api/signoff/exemptions` | `INSERT` | app service principal | `signoff_decisions` |
| **Record remediation** (Risk appetite) | `POST /api/appetite/remediations` | `INSERT` | app service principal | `signoff_decisions` |
| **Record approved board pack** (Risk appetite) | `POST /api/appetite/board-reports` | `INSERT` | app service principal | `signoff_decisions` |
| **Attest** a control (Model page) | `POST /api/frameworks/attestations` | `INSERT` | app service principal | `control_attestations` |

The app does not write to models, experiments, endpoints or monitors, and it does not persist
on-demand pre-validation results.

**One point of modification.** The app only inserts and enforces separation of duties before it
writes. Append-only is enforced by the app, by `delta.appendOnly = true` on the decision tables
(set by setup; Delta then refuses `UPDATE`, `DELETE` and `MERGE` on them), and by holding `MODIFY`
on them only for the app service principal; anyone else with `MODIFY` could insert rows with plain
SQL, or with table ownership turn the property off, bypassing every app check (independence, tier
policy, appetite block, evidence hash). What remains trusted: the service principal's credential,
the Databricks Apps proxy that sets the identity headers, workspace and metastore admins, and the
owners of the registry schema and tables. Use Delta table history and Unity Catalog audit logs to
detect changes; if you need storage-level immutability, add it on your side.

**`evidence_packs` is read only.** The app, `signoff_status` and `is_approved()` read the source
named by the `evidence_packs` variable and never write, comment, alter or drop it. Setup creates
an empty placeholder only for the default name in the registry schema when nothing exists there;
teardown never drops a source outside that schema.

### Other writes

- **Refresh job:** the registry's own tables (`model_inventory`, `lineage_edges`,
  `monitoring_snapshots`, `model_documentation`, `gap_findings`, `rule_catalog`, `tier_policy`,
  `coverage_gaps`, `model_consumers`, `appetite_*`, history tables, framework tables), plus one SQL
  alert for appetite breaches and decommission-notice alerts when emails are configured.
- **Explicit actions** in `src/osfi_mrm/actions.py`, only when someone calls them:
  `register_external_model()` creates a metadata-only Unity Catalog registered model;
  `decommission_model()` / `reactivate_model()` set `mrm_status` and related tags.
- **Setup** grants the app service principal (above), creates the `evidence_packs` placeholder
  when the default source is absent, and creates or updates the Genie space.
- **Prune:** a model that leaves scope is copied to `retired_models`, then deleted from
  `model_inventory`, `lineage_edges`, `monitoring_snapshots` and `gap_findings`
  (`src/osfi_mrm/registry/ops.py`). Decision, condition, attestation, pre-validation and history
  rows are kept as the audit record. Its `model_documentation` row is not deleted either.

## Data sensitivity: the registry copies source content

`model_documentation` holds, per model, the descriptions and tags, run parameters and metrics,
version history, the training notebook's cells **(markdown, code and text outputs)** exported by
the job identity, and data inputs. Anyone with `SELECT` on the registry can read it, whatever their
access to the original notebook or experiment. Treat the registry schema at the sensitivity of the
most sensitive notebook in scope, and keep personal or customer data out of notebook outputs.

## LLM usage

The repository's explicit foundation-model inference calls use Databricks Model Serving
endpoints. Genie, Genie One and `ai_parse_document` use separate managed-service paths;
`llm_endpoint` does not configure them. Nothing in this repository calls a model provider
directly; what a serving endpoint does with the request depends on the endpoint you configure.

| Feature | Trigger | Data sent | Endpoint set by |
|---|---|---|---|
| Pre-validation: planner, domain specialists, editor (`apps/mrm/mrm_agent/engine.py`) | **Pre-validate** in the app (as the user), or the `mrm_prevalidate` job | Guideline table of contents and section text; the model's inventory row, lineage, monitoring, open findings, sign-off decisions and `model_documentation` (including notebook code and outputs, truncated) | App: `MRM_LLM_ENDPOINT` env (bundle `llm_endpoint`). Job: `llm_endpoint` parameter |
| Rule proposal (`src/osfi_mrm/rules/candidates.py`) | `mrm_propose_rules` job | Guideline section text, the evidence vocabulary and the control catalog | `llm_endpoint` job parameter |
| Framework parser, job (`notebooks/14_parse_frameworks.py`) | `mrm_frameworks_parse` job | Parsed guideline page text and the control catalog | `llm_endpoint` job parameter |
| Framework parser, agent app (`agents/framework-parser`) | Callers of the deployed app | Same as the job | `LLM_ENDPOINT` in the app's `app.yaml`, written by `scripts/deploy_framework_agent.sh` (third argument) |
| Genie (Ask MRM) | The Ask MRM page, as the user | The question, the space's instructions and table metadata; Genie runs SQL over the registry as the user | Genie, not `llm_endpoint` |
| `ai_parse_document` (`src/osfi_mrm/guidelines.py`) | `mrm_load_guidelines` job | The guideline PDFs you upload | Databricks AI Functions; no endpoint setting |
| `mrm-board-pack`, `mrm-security-assessment` skills (`skills/`) | A user in Genie One | Results of registry functions the user runs (`board_summary()`, `security_evidence()`, `get_signoff()`, …) | Genie One, not `llm_endpoint` |

The parse agent's `agent.toml` also sends traces to the MLflow experiment
`/Shared/agentbricks_traces/osfi-fw-parser`; review that folder's permissions.

## Browser

`apps/mrm/mrm_app/static/index.html` loads, from the user's browser:

- the DM Sans font from Google Fonts (`fonts.googleapis.com`, `fonts.gstatic.com`), and
- the `marked` Markdown library from jsDelivr (`cdn.jsdelivr.net`), without a pinned integrity
  hash.

These requests reveal the user's IP address and the app's use to those CDNs, and the script runs
in the app's page. Registry data is not sent to them. To remove them, vendor both files into
`static/`.

## Lakebase ledger and the parse agent

- `resources/ledger.yml` creates a Lakebase Autoscaling project (`osfi-mrm-ledger-<target>`,
  `purge_on_delete: true`), used by the parse job and the parse agent when `framework_ledger` is
  set. It is optional: the default bundle does not include it and `framework_ledger` is blank.
- It stores, in schema `osfi_mrm` (`src/osfi_mrm/frameworks/idempotent.py`, `ledger.py`):
  `model_calls` (every raw model response), `parse_results` (each framework map with the source
  document) and `parse_attempts` (an audit of attempts). That is guideline text and model output,
  not registry data.
- The **parse agent** (`agents/framework-parser`) is an Agent Bricks app created by the Agent
  Bricks CLI, not by the bundle. It has **its own service principal** with `CAN_QUERY` on the
  model endpoint and `CAN_CONNECT_AND_CREATE` on the ledger database
  (`scripts/deploy_framework_agent.sh`). `databricks bundle destroy` and the teardown job **do
  not remove it**: delete it with `agentbricks deployments delete agent-bricks-osfi-fw-parser`.

## Residual risks

1. Anyone who holds `MODIFY` on the decision tables besides the app service principal (granted
   directly or inherited, or an admin or table owner) bypasses every app control (above).
2. The registry exposes harvested notebook source and outputs to every registry reader.
3. `model_documentation` rows for models that left scope are not purged.
4. The evidence-hash check only binds a decision to its evidence when a pack builder publishes to
   `evidence_packs`; nothing in this repository writes that table, so with the placeholder
   `is_approved()` and `model_facts.approved` (the dashboard, metrics and appetite) are false for
   every version.
5. Separation of duties compares identity strings (owner, developer, submitter, reviewer). A
   group as owner, or a shared or service identity, is not resolved to its members.
6. With `reviewer_group`, `approver_group` and `committee_group` left `null`, approval authority
   is anyone who can open the app (independence rules still apply).
7. Browser dependencies are fetched from public CDNs at runtime.
8. Prompts sent to the foundation model can contain notebook code and outputs; choose the
   endpoint, and its logging, accordingly.
9. The parse agent app outlives bundle teardown and is always on until stopped.
10. Pre-validation verdicts and drafted framework maps are model output. They are advisory and
    marked as such, but a reader can still over-trust them.
11. `decided_by` relies on the Databricks Apps proxy header; the app cross-checks it against the
    forwarded token's `current_user()` and refuses a mismatch.

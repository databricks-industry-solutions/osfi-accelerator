# OSFI Model Risk Management Accelerator

[![Databricks](https://img.shields.io/badge/Databricks-Solution_Accelerator-FF3621?style=for-the-badge&logo=databricks)](https://databricks.com)
[![Unity Catalog](https://img.shields.io/badge/Unity_Catalog-Enabled-00A1C9?style=for-the-badge)](https://docs.databricks.com/en/data-governance/unity-catalog/index.html)
[![Serverless](https://img.shields.io/badge/Serverless-Compute-00C851?style=for-the-badge)](https://docs.databricks.com/en/compute/serverless.html)

Follow one model from development to monitored use: train and register it in MLflow and Unity
Catalog, inspect its evaluation evidence in the MRM registry, record independent review and
approval, deploy the approved version, and monitor its performance. The registry collects
evidence from native Databricks assets; the app connects that evidence to governed decisions.
The explicit sample lifecycle job trains and deploys the worked example.

Start with the [single-model walkthrough](docs/model-lifecycle.md), also available through the
app's **Walkthrough** navigation. Use [Lakebase](docs/lakebase.md) for fast operational reads and
transactional data entry. Add institution-specific frameworks and controls after the lifecycle
is clear. OSFI E-23 supplies the shipped example rule pack and risk-tier policy; it does not
define the app's navigation or the lifecycle sequence.

Supporting references: [requirements](docs/requirements.md), [architecture](docs/architecture.md),
[rule packs](docs/rule-packs.md), [OSFI rule mapping](docs/e23-mapping.md), and the
[customer brief](docs/solution-brief.pdf). The [standalone E-23 reference](docs/e23-guide.html)
remains in the documentation for framework-specific research.

![Architecture](docs/images/architecture.png)

For MLflow ML, a custom LLM with its own trained weights, and provider or Databricks model
services, follow [Three model classes, one lifecycle](docs/model-classes.md). Each class records
versioned performance evaluations in the MRM registry before independent review and approval.

To turn a framework PDF or Excel workbook into governed evidence checks, use the
[framework controls manual](docs/framework-controls-manual.md) or its
[PDF edition](docs/framework-controls-manual.pdf), also available on the app's Guidelines and
Coverage pages. It defines the concepts and follows source ingestion, draft extraction,
human review, validation, publication and ongoing findings.

## What's included

| Component | What it provides |
|---|---|
| Single-model walkthrough | One synthetic credit model: train/register/evaluate, refresh evidence, review/approve, serve the exact approved version, monitor. See [docs/model-lifecycle.md](docs/model-lifecycle.md) |
| Refresh job | Discovers models in scope, harvests their evidence, runs the rule pack, measures the risk appetite, reports models not yet inventoried, and archives models that left scope |
| Registry | Delta tables and views in one schema: inventory, lineage, monitoring, documentation, findings, decisions, sign-off status, appetite, history, coverage. See [docs/architecture.md](docs/architecture.md) |
| Rule pack | `src/osfi_mrm/rules/packs/osfi_e23.yaml`: deterministic rules numbered by E-23 principle, and the risk-tier policy. See [docs/rule-packs.md](docs/rule-packs.md) |
| Sign-off | Reviewers and approvers decide as themselves, with independence, residual risk and the tier policy enforced. See [docs/signoff.md](docs/signoff.md) |
| Risk appetite | Published limits measured on every refresh; each alerts by email or blocks approvals until remediated. A synthetic sample statement ships. See [docs/risk-appetite.md](docs/risk-appetite.md) |
| MRM app | Walkthrough, Overview, printable evidence pack per model, Coverage, Sign-off, Risk appetite, Guidelines, Ask (Genie), all on behalf of the signed-in user |
| Genie space | Instructions, example SQL and benchmarks over the registry and the `mrm_metrics` metric view |
| Board reporting | The **MRM executive** AI/BI dashboard, and the `mrm-board-pack` Genie One skill ([skills/](skills/README.md)) that drafts the quarterly pack for the committee to approve |
| Model users | `model_consumers`: endpoint callers, readers of the model's output tables, Delta Sharing recipients, from system tables; decommission notices emailed to them |
| Security assessment | Deployment rules over AI Gateway and endpoint evidence, a `security` attestation required per tier, and the `mrm-security-assessment` skill that drafts the B-13 / E-21 assessment |
| Pre-validation (optional) | An advisory agent that checks a model's documentation against a guideline's text, citing every verdict. See [docs/agentic-evaluation.md](docs/agentic-evaluation.md) |
| Samples | Four synthetic workloads: a served credit-risk classifier, an experiment-only claims GLM, a model-of-models capital simulation, and a GenAI underwriting agent |

## One-call actions

| Task | Call | E-23 |
|---|---|---|
| Approve, condition or reject | **Record a decision** on the Model page, or `POST /api/signoff/decisions` | 3.4 |
| Check approval (deployment gate, Genie, MCP) | UC function `is_approved(model_key, version)` | 3.4, 3.5 |
| Exempt a negligible-risk model | **Approve exemption** on the Overview, or `POST /api/signoff/exemptions` | 2.2 |
| Record an appetite remediation plan | **Record remediation** on Risk appetite, or `POST /api/appetite/remediations` | 2.2 |
| Inventory a vendor or off-platform model | `osfi_mrm.actions.register_external_model(name, description, origin="vendor")` | 2.1 |
| Decommission | `osfi_mrm.actions.decommission_model(name, reason, retain_until=...)` | 3.6 |
| Approve the board pack | **Record approved board pack** on Risk appetite, or `POST /api/appetite/board-reports` | 1.1, 1.2 |
| Attest a served model's security | **Record a decision** with role *Security attestation*, or `POST /api/signoff/decisions` with `"role": "security"` | 3.5 (B-13, E-21) |

## Prerequisites

- A Unity Catalog workspace with serverless compute.
- A catalog in which you can create schemas.
- A serverless or Pro SQL warehouse (required by Genie). By default the bundle looks up a warehouse
  named "Shared Unity Catalog Serverless"; if your workspace has none with that name, pass
  `--var warehouse_id=<id>` on every bundle command (deploy, run, destroy, validate).
- Databricks CLI >= 1.14.0.
- Access to a Databricks-hosted foundation model endpoint (default `databricks-claude-sonnet-4-6`).

## Start with one model

```bash
databricks bundle deploy --profile <profile> --var catalog=<your_catalog>
databricks bundle run mrm_setup --profile <profile> --var catalog=<your_catalog>
databricks bundle run mrm_model_lifecycle --params lifecycle_step=train --profile <profile> --var catalog=<your_catalog>
databricks bundle run mrm_refresh --profile <profile> --var catalog=<your_catalog>
```

Choose a profile explicitly and add `--var warehouse_id=<id>` if needed (see prerequisites).
Open the app's **Walkthrough**, select the new `pd_lifecycle` model, and complete independent
review and approval before running the separate `serve` step. The
[walkthrough](docs/model-lifecycle.md) gives the commands, expected evidence, and monitoring
step. With Lakebase enabled, run the documented synchronization after refresh and after app
decisions so Unity Catalog deployment gates see current evidence.

The setup job creates the registry and samples schemas and marks them as accelerator-managed.
It refuses to use an existing unmarked schema; choose other names with
`--var registry_schema=<name>` / `--var samples_schema=<name>`.
The app deploys as `mrm-registry-<target>`; find its URL with
`databricks bundle summary --profile <profile> --var catalog=<your_catalog>`.

## Optional: populate the four-workload showcase

The larger showcase demonstrates an already served credit-risk classifier, a claims GLM,
a capital simulation and an underwriting agent. Its sample jobs create serving endpoints
before MRM review to populate illustrative evidence. Use the single-model walkthrough above
to follow the approval-before-serving sequence.

```bash
databricks bundle run osfi_mrm_install --profile <profile> --var catalog=<your_catalog>
```

Alternatively, clone this repository into a workspace Git folder, deploy through the Asset
Bundle editor, and run **OSFI MRM - install** for the showcase.

The install job runs four stages in order: `setup` (schemas, tables, Genie space, app grants),
`sample_models` (the four workloads), `mrm_refresh` (discover, harvest, gap analysis, risk appetite) and
`mrm_validate` (registry invariants). The first run took about 25 minutes in testing, most of it
waiting for the credit-risk serving endpoint; the agent endpoint keeps provisioning for a few
minutes after the job finishes. The app is deployed as `mrm-registry-<target>`; its URL is shown by
`databricks bundle summary --var catalog=<your_catalog>`.

The app looks up the Genie space id on the first Ask request after `setup` has created the space,
then caches it. If a later `setup` run recreates a deleted space, restart the app
(`databricks bundle run mrm_registry ...`, as above). Until the space exists the Ask tab reports
that it is not set up.

If the workspace has reached its data-quality monitor quota, the samples log a warning and continue
without their monitors; the registry then reports the corresponding monitoring gaps.

**Access to the app.** Every read runs on behalf of the signed-in user (scopes `sql` and
`dashboards.genie`), so each viewer needs `CAN_USE` on the warehouse, `SELECT` on the registry
tables, and `CAN_RUN` on the "MRM Registry" Genie space for the Ask tab. Unity Catalog grants
decide what each person sees in warehouse mode. Lakebase mode uses caller-specific PostgreSQL
roles and grants; follow [Lakebase setup and migration](docs/lakebase.md) before enabling it.



## Agentic pre-validation (optional)

Download the guideline PDFs listed in `guidelines/MANIFEST.md`, upload them to the `guidelines` volume, and load them. Then pre-validate from a model's page in the app, or for the whole estate as a job:

```bash
databricks fs cp CA_OSFI_E-23_Model-Risk-Management_2027.pdf \
  dbfs:/Volumes/<your_catalog>/mrm_registry/guidelines/raw/
databricks bundle run mrm_load_guidelines --var catalog=<your_catalog>
databricks bundle run mrm_prevalidate --var catalog=<your_catalog>
```

An agent reads the guideline section by section and judges each model's documentation and
evidence against it (`ready`, `strengthen`, `missing`, `over_indexed`, `deferred`,
`not_applicable`). Every verdict is cited to the guideline text. The results are advisory, show on
the app's Model page, and never become gap findings. See
[docs/agentic-evaluation.md](docs/agentic-evaluation.md).


## Bring your own models

By default only the sample schema is in scope. To inventory your own estate:

- Widen `--var discovery_scopes=<catalog>[,<catalog.schema>...]` (a bare catalog covers all its
  schemas). Every Unity Catalog model in scope is picked up; no tags are needed.
- Tag experiment-only models with `mrm_in_scope=true` so they appear even though unregistered.
- Tag anything to leave out with `mrm_exclude=true`.
- Add or remove scopes at runtime, without redeploying, with `notebooks/manage_scope.py`.
- Schedule `mrm_refresh`: it is deployed paused; unpause it in the Jobs UI.

Details and the full tag contract: [docs/bring-your-own-models.md](docs/bring-your-own-models.md).


## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `catalog` | none (required) | Catalog for the registry and sample schemas |
| `registry_schema` | `mrm_registry` | Schema holding the registry tables |
| `samples_schema` | `mrm_samples` | Schema holding the sample workloads |
| `discovery_scopes` | `<catalog>.<samples_schema>` | Comma-separated catalogs or `catalog.schema` entries to govern |
| `warehouse_id` | lookup of "Shared Unity Catalog Serverless" | Serverless or Pro SQL warehouse for the app and Genie |
| `llm_endpoint` | `databricks-claude-sonnet-4-6` | Foundation model endpoint used by the agents |
| `refresh_schedule` | `0 0 6 * * ?` | Quartz cron for the refresh job (deployed paused) |
| `appetite_emails` | empty | Comma-separated addresses the risk appetite breach alert emails |

See [docs/configuration.md](docs/configuration.md).

## Clean up

```bash
./scripts/cleanup.sh [--force] --var catalog=<your_catalog> [--var warehouse_id=<id>] -p <profile>
```

The script asks for confirmation, runs the `mrm_teardown` job and then
`databricks bundle destroy --auto-approve`. Teardown deletes the serving endpoints for models in the
managed schemas, their data-quality monitors, the recorded Genie space, the experiment and
monitoring folders under the bundle workspace directory, and drops both managed schemas. It only
touches schemas carrying the accelerator's ownership marker and is safe to re-run.

If teardown fails, the script stops before `bundle destroy` (teardown may have partly run and is safe
to re-run), because destroy also removes the teardown job. Fix the error and re-run, or add `--force` to destroy the bundle anyway (runtime
resources such as endpoints and schemas may then be left behind).

## Repository layout

```
databricks.yml        Bundle: variables and targets
resources/            Jobs (model lifecycle, install, setup, sample models, refresh, validate, load guidelines,
                      pre-validate, propose rules, teardown) and the app
notebooks/            Job entry points and manage_scope.py
src/osfi_mrm/         Discovery, harvest, registry, rule packs, gap analysis, risk appetite,
                      guideline corpus, pre-validation, actions, refresh, teardown
dashboards/           The MRM executive AI/BI dashboard
skills/               Genie One skills (mrm-board-pack)
samples/              Synthetic workloads; credit_pd also powers the single-model walkthrough
guidelines/           Guideline catalog (MANIFEST.md); PDFs are downloaded, not committed
apps/mrm/             Databricks App (Flask + a static single-page UI) and mrm_agent, the
                      pre-validation agent shared by the app and the jobs
docs/                 Model lifecycle walkthrough, Lakebase, requirements, brief, architecture and data model,
                      E-23 mapping, rule packs, sign-off, risk appetite, pre-validation,
                      bring-your-own-models, configuration; samples/ (synthetic appetite statement)
tests/                Unit and bundle-contract tests
```

## Development

```bash
uv sync
uv run pytest          # includes the app tests (tests/unit/app)
```

## Disclaimer

This accelerator is evidence tooling. It is not a compliance determination and does not certify
conformance with OSFI Guideline E-23. The gap analysis supports, and does not replace, an
institution's model risk management function and independent model validation. Setting the risk
appetite, the rating methodology, board reporting and pre-deployment security assessments remain
the institution's; see [docs/requirements.md](docs/requirements.md).

## Third-party package licenses

&copy; 2026 Databricks, Inc. All rights reserved. The source in this project is provided subject to the Databricks License [https://databricks.com/db-license-source]. All included or referenced third party libraries are subject to the licenses set forth below.

License identifiers below come from each package's published metadata.

| Package | License | Copyright |
|---------|---------|-----------|
| mlflow | Apache-2.0 | Databricks, Inc. |
| databricks-sdk | Apache-2.0 | Databricks, Inc. |
| databricks-langchain | Apache-2.0 | Databricks, Inc. |
| databricks-agents | Databricks Proprietary License | Databricks, Inc. |
| langgraph | MIT | LangChain, Inc. |
| pydantic | MIT | Pydantic Services Inc. and contributors |
| PyYAML | MIT | Ingy döt Net; Kirill Simonov |
| pandas | BSD-3-Clause | AQR Capital Management, Lambda Foundry, PyData Development Team and contributors |
| numpy | BSD-3-Clause (bundled components: 0BSD, MIT, Zlib, CC0-1.0) | NumPy Developers |
| scikit-learn | BSD-3-Clause | The scikit-learn developers |
| xgboost | Apache-2.0 | XGBoost contributors |
| statsmodels | BSD-3-Clause | Jonathan E. Taylor, Skipper Seabold, Josef Perktold, statsmodels developers |
| Faker | MIT | Daniele Faraglia |
| Flask | BSD-3-Clause | Pallets |
| flask-restx | BSD-3-Clause | python-restx Authors |
| gunicorn | MIT | Benoit Chesneau and contributors |
| Pillow | MIT-CMU | Jeffrey A. Clark and contributors |
| marked (loaded from a CDN by the app) | MIT | Christopher Jeffrey and the Marked contributors |

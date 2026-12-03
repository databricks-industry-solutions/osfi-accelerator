# OSFI E-23 Model Risk Management Accelerator

[![Databricks](https://img.shields.io/badge/Databricks-Solution_Accelerator-FF3621?style=for-the-badge&logo=databricks)](https://databricks.com)
[![Unity Catalog](https://img.shields.io/badge/Unity_Catalog-Enabled-00A1C9?style=for-the-badge)](https://docs.databricks.com/en/data-governance/unity-catalog/index.html)
[![Serverless](https://img.shields.io/badge/Serverless-Compute-00C851?style=for-the-badge)](https://docs.databricks.com/en/compute/serverless.html)

## The problem

OSFI Guideline E-23 (effective May 2027) expects federally regulated financial institutions to keep a
complete model inventory, govern models in proportion to their risk across the whole lifecycle, and
show evidence of validation and ongoing monitoring for every model, including AI/ML models and
models that depend on other models. In practice that evidence is scattered: training runs sit in one
team's experiments, serving and monitoring in another's, and the inventory is a spreadsheet.

## The approach

Teams keep following Databricks best practice: MLflow 3 tracking, the Unity Catalog model registry,
Model Serving with AI Gateway inference tables, data-quality monitoring, and MLflow GenAI
evaluation. This accelerator **reads** those native assets into one governed registry, scores each
model against deterministic E-23 rules (a versioned rule pack), records the sign-off state of
each model version, and shows the result in an app and a Genie space.
Nothing is imposed back onto model development, and the registry never writes to the source
assets.

## How the pieces fit: the E-23 engagement

This repository is the **backbone** of a complete OSFI E-23 engagement. The accelerator — its E-23 rule
pack, the registry schema, and the gap scorecard — is the single source of truth, and
every other piece of material derives its claims from it, so the story stays consistent from the
boardroom to the notebook. A Databricks account team can help deliver each of the following, in the
sequence that moves an institution from awareness to a working deployment:

A two-page **solution brief** for customers summarizes the accelerator against E-23:
[docs/solution-brief.pdf](docs/solution-brief.pdf) (source: [docs/solution-brief.html](docs/solution-brief.html);
re-render with `scripts/render_brief.sh`). An **interactive guide** walks E-23 section by section,
boxing each requirement's passage beside how the accelerator meets it:
[docs/e23-guide.html](docs/e23-guide.html). The same guide is the app's **E-23 guide** link, where
it draws the box on your loaded copy of E-23 and links to the live evidence.

1. **Blog — awareness, for everyone.** A short, public explainer of how Databricks helps federally
   regulated institutions govern model risk under E-23. It sets the context for a broad audience and
   opens the conversation.
2. **L100 executive presentation — the "why," for the C-suite** (CRO, CDO, CIO, CFO). Frames E-23 as
   a board-level, enterprise mandate and makes the case for governing every model — classic ML,
   generative, and vendor — on one platform. It secures executive sponsorship.
3. **L200 technical walkthrough — the "how," for practitioners** (model risk, ML platform, data
   governance). Goes requirement by requirement through E-23 and shows how Databricks evidences each
   one. It builds technical confidence and a shared vocabulary with the model risk function.
4. **Implementation guide — the "do," for delivery teams.** The step-by-step plan to stand the
   accelerator up, point it at the institution's own estate, read the gap scorecard, and close the
   highest-severity gaps first.
5. **Accelerator application — the proof, hands-on.** This repository and the MRM Registry app:
   deploy it, discover and harvest the real estate, and show the live model inventory and E-23
   coverage. It is the tangible artifact that every other piece describes.

The flow runs top to bottom — the blog or an executive briefing opens the door, the technical
walkthrough earns confidence, the implementation guide plans the work, and the accelerator proves it
on the customer's own models — but each piece also stands on its own. The E-23 mapping in
[docs/e23-mapping.md](docs/e23-mapping.md), the rule pack and the app's Coverage tab are the
authoritative mapping; keep this README and that mapping current, and the presentations, guide, and blog stay
aligned to them.

## What's included

| Component | What it provides |
|---|---|
| Sample workloads (4 archetypes) | A served and monitored credit-risk classifier, an experiment-only claims GLM, a model-of-models capital simulation, and a GenAI underwriting agent. All data is synthetic. |
| Registry tables | `model_inventory`, `lineage_edges`, `monitoring_snapshots`, `gap_findings`, `harvest_scopes`, plus the `mrm_scorecard` view, with Unity Catalog comments |
| Refresh job | Discovers models in scope, harvests their evidence, and prunes models that left scope |
| Rule packs | Deterministic evidence rules as YAML, one pack per guideline; the `osfi_e23` pack uses E-23's own principle numbers. See [docs/rule-packs.md](docs/rule-packs.md) |
| Agent-to-rule path (optional) | A job that reads a guideline section by section and proposes rules in the same format; a person reviews and promotes them |
| Agentic pre-validation | A planner and parallel domain specialists assess each model's documentation and evidence against a guideline, requirement by requirement, with every verdict cited to the guideline text. Runs on demand in the app or as a job. Advisory. See [docs/agentic-evaluation.md](docs/agentic-evaluation.md) |
| Sign-off record | Reviewers and approvers record decisions (approve, condition, reject, with the residual risk) from the app, as themselves, independent of the model's owner and developer. Stored append-only in `signoff_decisions`, with the open findings at decision time; `signoff_status` view and a sign-off queue. See [docs/signoff.md](docs/signoff.md) |
| Decommission record | A model that leaves scope is archived into `retired_models` (last inventory row, version history, declared dependencies) before it is purged; shown on the app's Overview |
| MRM app | Flask Databricks App, on behalf of the signed-in user. **Model** is a printable evidence pack in MRM document order (descriptions, version history, notebook, parameters, metrics, signature, lineage, findings, sign-off), with per-section guidance and on-demand pre-validation against any loaded guideline, every citation highlighted on its page. Also Overview, Coverage, Sign-off, Guidelines and Ask (Genie) tabs |
| Guideline catalog | `guidelines/MANIFEST.md`: 20 MRM and AI-risk guidelines across 10 jurisdictions or frameworks, with editions, status and sources, parsed into a searchable corpus |
| Genie and Genie Code | A Genie space seeded with instructions, example SQL, joins and benchmarks; two Genie Code skills (`genie-code/`) to scaffold MRM documentation and close a model's gaps |
| Genie space | Natural-language questions over the registry tables (created by the setup job) |
| MRM assistant (optional) | A governance Q&A agent over Unity Catalog functions, evaluated with MLflow GenAI scorers |

## Architecture

![Architecture](docs/images/architecture.png)

Discovery scopes (catalogs or schemas) are resolved by the refresh job. It lists Unity Catalog
models and MLflow experiments opted in with tags, then harvests registry metadata, lineage, serving
endpoints, monitors and evaluation runs through the MLflow and Databricks SDK APIs. Records are
written to the registry schema; the active rules of each rule pack then derive findings. The app and the Genie space
read the registry tables and the `mrm_scorecard` view. See [docs/architecture.md](docs/architecture.md).

## E-23 mapping

The accelerator meets E-23 through four platform pillars — **Unity Catalog** (inventory, ownership,
lineage, governed tags), **Unity Gateway** (GenAI/vendor endpoints, usage and inference logging),
**MLflow** (experiments, versions, aliases, evaluation) and **Lakehouse Monitoring** (drift,
accuracy, data quality) — plus platform jobs and bundles that automate the harvest. Every model's
evidence is read into the registry and checked by the rules in the `osfi_e23` pack.

E-23 has three outcomes and twelve principles, each mapped to one or more pillars:

- **Enterprise-wide understanding** — 1.1 organizational enablement, 1.2 MRM framework,
  1.3 appropriate model use.
- **Risk-based approach** — 2.1 identification & inventory, 2.2 model risk rating,
  2.3 risk management intensity.
- **Full lifecycle governance** — 3.1 policies/controls & rationale, 3.2 model data,
  3.3 model development, 3.4 review & approval, 3.5 deployment, 3.6 monitoring & decommission.
- **Appendix 1** — the model-inventory fields.

The full requirement-by-requirement detail — for each principle, the Databricks feature and metadata
to fetch, how the accelerator harvests and automates it, and how it surfaces in the app — is in
**[docs/implementation-guide.md](docs/implementation-guide.md)** (with a static
`docs/implementation-guide.html` to present from). The principle → evidence → gap-rule table is in
[docs/e23-mapping.md](docs/e23-mapping.md).

## Prerequisites

- A Unity Catalog workspace with serverless compute.
- A catalog in which you can create schemas.
- A serverless or Pro SQL warehouse (required by Genie). By default the bundle looks up a warehouse
  named "Shared Unity Catalog Serverless"; if your workspace has none with that name, pass
  `--var warehouse_id=<id>` on every bundle command (deploy, run, destroy, validate).
- Databricks CLI >= 1.14.0.
- Access to a Databricks-hosted foundation model endpoint (default `databricks-claude-sonnet-4-6`).

## Install

```bash
databricks bundle deploy --var catalog=<your_catalog>
databricks bundle run osfi_mrm_install --var catalog=<your_catalog>
databricks bundle run mrm_registry --var catalog=<your_catalog>   # restart the app (see below)
```

Add `-p <profile>` to select a CLI profile, and `--var warehouse_id=<id>` if needed (see above).

Alternatively, in the workspace: clone this repository into a Git folder, open the Asset Bundle
editor, click **Deploy**, then run the job **OSFI MRM - install** from the Deployments tab.

The install job runs four stages in order: `setup` (schemas, tables, Genie space, app grants),
`sample_models` (the four workloads), `mrm_refresh` (discover, harvest, gap analysis) and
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

The setup job creates the registry and samples schemas and marks them as accelerator-managed. It
refuses to run if either schema already exists without that marker; choose other names with
`--var registry_schema=<name>` / `--var samples_schema=<name>`.

**Access to the app.** Every read runs on behalf of the signed-in user (scopes `sql` and
`dashboards.genie`), so each viewer needs `CAN_USE` on the warehouse, `SELECT` on the registry
tables, and `CAN_RUN` on the "MRM Registry" Genie space for the Ask tab. Unity Catalog grants
decide what each person sees.

## Rule packs and sign-off

Gap findings come from `src/osfi_mrm/rules/packs/osfi_e23.yaml`. To add a rule, or a pack for
another guideline, edit YAML and redeploy; no Python changes are needed. The optional job proposes
rules from a parsed guideline. A person reviews each proposal, and accepted rules are promoted
into a pack through Git:

```bash
databricks bundle run mrm_propose_rules --var catalog=<your_catalog>
```

## Governing models with native Unity Catalog

Everything is Unity Catalog objects and tags; each action is one call, and the same can be done
from Catalog Explorer, the MLflow API or Terraform.

| Task | One call | E-23 |
|---|---|---|
| Inventory a vendor or off-platform model | `osfi_mrm.actions.register_external_model(name, description, origin="vendor", ...)`: a metadata-only UC registered model | 2.1, Appendix 1 |
| Approve, condition or reject | **Record a decision** on the app's Model page, or `POST /api/signoff/decisions` | 3.4 |
| Check approval (deployment gate, Genie, MCP) | UC function `is_approved(model_key, version)`; also `get_signoff(model_key)`, `list_models_due_for_review()` | 3.4, 3.5 |
| Decommission | `osfi_mrm.actions.decommission_model(name, reason, retain_until=...)`: sets `mrm_status=decommissioned`; the model stays in UC and in the inventory | 3.6, 2.1 |
| Breach thresholds | A Databricks SQL alert on the model's inference or monitor metric tables. A `TRIGGERED` alert is a high finding and sends the model back to review | 3.6, 3.4 |
| Contingency | The `mrm_fallback` tag (a fallback model URI or procedure) | 3.6 |
| Risk-based intensity | `tier_policy` in the rule pack: review interval and the reviewer / approver group per tier, enforced at sign-off with `is_account_group_member()` | 2.3 |

**Risk appetite (1.2, 2.2).** The published model risk appetite becomes measurable limits
(`src/osfi_mrm/appetite/statements/`, a synthetic sample ships). Every refresh measures them
against the governed `model_facts` / `mrm_metrics` metric view and shows them on the app's
**Risk appetite** page. Like a serverless budget policy, each limit is `alert` (email the
`appetite_emails` recipients) or `block` (also refuse approvals in its scope until a remediation
plan is recorded). See [docs/risk-appetite.md](docs/risk-appetite.md).

The refresh also writes `coverage_gaps` (every UC model you can see that is not inventoried, with
the reason: the survey of E-23 2.1) and appends `findings_history` and `scorecard_history` for
point-in-time reporting (1.2).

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

Reviewers and approvers record sign-off decisions from a model's page in the app (**Record a
decision**). Grant `MODIFY` on `signoff_decisions` to the review and approval groups only. Once
decisions are flowing, set the two proposed approval rules in the pack to `active`.
See [docs/rule-packs.md](docs/rule-packs.md) and [docs/signoff.md](docs/signoff.md).

## Bring your own models

By default only the sample schema is in scope. To inventory your own estate:

- Widen `--var discovery_scopes=<catalog>[,<catalog.schema>...]` (a bare catalog covers all its
  schemas). Every Unity Catalog model in scope is picked up; no tags are needed.
- Tag experiment-only models with `mrm_in_scope=true` so they appear even though unregistered.
- Tag anything to leave out with `mrm_exclude=true`.
- Add or remove scopes at runtime, without redeploying, with `notebooks/manage_scope.py`.
- Schedule `mrm_refresh`: it is deployed paused; unpause it in the Jobs UI.

Details and the full tag contract: [docs/bring-your-own-models.md](docs/bring-your-own-models.md).

## Optional: MRM assistant

```bash
databricks bundle run mrm_assistant --var catalog=<your_catalog>
```

This registers, evaluates and deploys a tool-calling agent that answers governance questions using
the registry's Unity Catalog functions only.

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
resources/            Jobs (install, setup, sample models, refresh, validate, assistant, load guidelines,
                      pre-validate, propose rules, teardown) and the app
notebooks/            Job entry points and manage_scope.py
src/osfi_mrm/         Discovery, harvest, registry, rule packs, gap analysis, guideline corpus,
                      agentic pre-validation, refresh, teardown
samples/              Four synthetic sample workloads (credit PD is the fully documented E-23 example)
guidelines/           Guideline catalog (MANIFEST.md); PDFs are downloaded, not committed
genie-code/           Genie Code skills for model developers
apps/mrm/             Databricks App (Flask + a static single-page UI) and mrm_agent, the
                      pre-validation agent shared by the app and the jobs
docs/                 Architecture and data model, E-23 mapping, rule packs, agentic evaluation,
                      sign-off, bring-your-own-models, configuration; docs/dev/ for development
                      notes (including the feature diff against the field MRM prototype)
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
institution's model risk management function and independent model validation. Several E-23
expectations (independent validation sign-off, risk appetite, design documentation, re-validation
scheduling, remediation tracking) are policy and process matters that are not automated; see
[docs/e23-mapping.md](docs/e23-mapping.md).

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

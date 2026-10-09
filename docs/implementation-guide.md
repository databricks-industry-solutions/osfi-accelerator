# OSFI E-23 implementation guide

The L100 executive presentation makes the case for *why* an institution should govern every model —
classic ML, generative, and vendor — on one platform ahead of E-23's May 1, 2027 effective date.
This guide is the detail that follows that conversation. For each E-23 requirement it states the
Databricks feature and the metadata to fetch, how this accelerator harvests and automates it, and
how it surfaces in the MRM Registry app.

It is the technical companion to the code: every "In this accelerator" note below points at the
exact harvester (`src/osfi_mrm/harvest/readers.py`), registry table/column, gap rule
(`src/osfi_mrm/gaps/rules.py`), and app view that implements the mapping.

> **Disclaimer.** This accelerator is enabling technology and evidence tooling. It does not make an
> institution compliant with OSFI Guideline E-23, and it does not replace the model risk management
> function or independent validation. Several E-23 expectations are policy and process matters that
> the platform does not automate; see **What the institution still owns**.

## How to read this guide

- **Pillars.** `UC` Unity Catalog · `GW` Unity Gateway · `ML` MLflow · `MON` Lakehouse Monitoring ·
  `PLAT` Platform (jobs, bundles, system tables, dashboards) · `INST` Institution (policy, not
  platform).
- **†** marks a capability in Beta / Public Preview / Experimental as of 2026-10-06. Verify its
  status against current documentation before relying on it for an examination.
- **E-23 numbering.** This guide uses the final guideline's numbering (1.1–3.6 and Appendix 1). The
  app's E-23 coverage tab and `docs/e23-mapping.md` still carry older `§P` labels — see
  **Numbering to realign**.
- **Automated vs. configured.** Each section separates what the **accelerator harvests
  automatically** today from what is a **platform capability** the institution configures, a
  **convention** (a tag/description standard), or a **manual / institution-owned** process. The deck
  maps the full platform; the accelerator harvests the subset that can be read back as evidence.

## At a glance: every E-23 section by pillar

A blank cell means the pillar is not used for that section.

| E-23 section | Unity Catalog | Unity Gateway | MLflow | Lakehouse Monitoring |
|---|---|---|---|---|
| 1.1 Organizational enablement | Ownership & privileges · ABAC GRANT policies † | Model services (permissions) | | |
| 1.2 MRM framework | Models in UC · Audit log system table † | Usage tracking | MLflow system tables † | Data profiling · SQL alerts |
| 1.3 Appropriate model use | Certified / deprecated flags · Column-level lineage | Usage tracking | Aliases & version tags | |
| 2.1 Identification & inventory | Models in UC · Catalog Explorer | Model provider services · MCP services | Experiment tracking · MLflow system tables † | |
| 2.2 Model risk rating | Governed tags · Data Classification | Usage tracking | | Anomaly detection † · Data profiling |
| 2.3 Risk management intensity | ABAC policies on tags | Rate limits · Budgets † · Guardrails † | Deployment jobs + approval † | Data profiling |
| 3.1 Policies, controls & rationale | Ownership & privileges · Data Classification | Guardrails † | Model evaluation (SHAP) | Fairness & bias metrics |
| 3.2 Model data | Column-level lineage · Data Classification | | Dataset tracking | Data profiling · Anomaly detection † · Pipeline expectations |
| 3.3 Model development | Feature tables & lineage | | Experiment tracking · LLM judges & scorers · Prompt Registry † | |
| 3.4 Model review & approval | Ownership & privileges | Model provider services | Run comparison · Deployment jobs + approval † · Expert labeling | SQL alerts |
| 3.5 Model deployment | Workspace-catalog binding | Traffic splitting & fallbacks · Rate limits | Deployment jobs + approval † · Model signatures · Model Serving | |
| 3.6 Monitoring & decommission | Model-service lineage · Certified / deprecated flags | Inference tables · Traffic splitting & fallbacks | MLflow Tracing · Production monitoring † | Drift & accuracy metrics · SQL alerts |
| App. 1 Inventory fields | Models in UC · Column-level lineage | Model provider services | LoggedModel · Dataset tracking | Anomaly detection † |

The accelerator's **refresh job** reads the subset of this that can be harvested as evidence (the UC
registry, MLflow runs and the `MLmodel` resources block, serving endpoints with their Unity Gateway
inference tables, data-quality monitors, and GenAI evaluation runs) into the registry schema, then
the gap rules score it. The rest of the matrix is platform the institution configures.

---

## Outcome 1 — Enterprise-wide understanding

### 1.1 Organizational enablement (§B.1)

Defined roles, accountabilities and skills for MRM, with resources directed at identified risks.

| What E-23 requires | How Databricks delivers (pillar) | Evidence for the examiner |
|---|---|---|
| Roles defined: owner, developer, reviewer, approver, user | Account groups synced from Entra ID (SCIM), one per MRM role, each granted UC privileges per role `UC` | `information_schema` privilege views show who holds each role on every model |
| Accountability per model is explicit | Registered-model OWNER set to a group; governed tags `model_owner` / `model_developer` `UC` | Ownership in Catalog Explorer; ownership changes in `system.access.audit` |
| Separation of build / challenge / approve | Developers write only to dev catalogs; reviewers read-only; only approvers set prod aliases `UC` | Privilege model is reviewable; alias/tag changes attributed in the audit log |
| Skills for novel technologies (AI) | Databricks Academy ML & GenAI tracks and certifications; enablement `INST` | Training completions tracked by the institution |
| Resources allocated to identified risks | Billing system tables with custom tags (`model`, `risk_tier`, `LOB`) `PLAT` | Spend/effort per risk tier from `system.billing.usage` |

**In this accelerator.** The harvester fetches the registered-model **owner** via the UC Models SDK
(`readers.read_registry`, `w.registered_models.get(...).owner`) into `model_inventory.owner`; the
`ownership` gap rule raises `info` when it is null. Surfaced on the app's **Overview** and **Model
detail** views. The role groups, ABAC separation of duties, training and billing tags are **platform
/ institution** configuration — the accelerator does not harvest them.

### 1.2 MRM framework (§B.2)

A framework to identify, assess, manage, monitor and report on model risk, consistently.

| What E-23 requires | How Databricks delivers (pillar) | Evidence for the examiner |
|---|---|---|
| Identify models across the enterprise | One registry for every model type — classic ML, GenAI, agents, vendor endpoints — as UC securables `UC` | Single enterprise inventory, searchable in Catalog Explorer |
| Assess model risk | Governed tag `risk_tier` with a controlled value list; only the risk function assigns it `UC` | A rating on every model, with an audited change history |
| Manage model risk with controls | ABAC policies keyed on governed tags; workspace bindings keep tier-1 assets in prod `UC` | Policies are declarative and inspectable |
| Monitor model risk | Lakehouse Monitoring on inference tables plus data-quality monitoring on inputs `MON` | Metric tables and alert history per model |
| Transparent, consistent reporting | AI/BI dashboards and Genie over system tables with row-level scoping `PLAT` | Board, MRM-committee and LOB views from one dataset |
| Fits the broader framework; external models per B-10 | External and foundation models governed through Unity Gateway; inventory exported to GRC via APIs `GW` | Vendor models appear in the same inventory and logs |

**In this accelerator.** The accelerator **is** the single enterprise inventory: discovery writes
every registered model, opted-in experiment-only model, and served model to `model_inventory`, and
the **Ask MRM** tab runs the Genie space over the registry tables and `mrm_scorecard` view —
directly the "identify" and "report" rows. Monitoring evidence lands in `monitoring_snapshots`.
`risk_tier` is read from `model_inventory.details.risk_tier` when present (a **convention** — the
accelerator does not assign it); ABAC, workspace bindings and GRC export are **platform**.

### 1.3 Appropriate model use (§B.3)

Models used only where they contribute, and modified, replaced or retired when no longer fit.

| What E-23 requires | How Databricks delivers (pillar) | Evidence for the examiner |
|---|---|---|
| Use limited to approved purposes | EXECUTE on models and CAN QUERY on endpoints granted only to approved groups/SPs `UC` | Grant list equals the approved-use list |
| Approved uses documented | Model description + governed tag `approved_use`; model card logged as an MLflow artifact `UC` | Approved use held alongside the model |
| Detect actual (and off-label) use | Unity Gateway usage system table † and inference tables show caller, volume, payload `GW` | Who called which model, and when |
| Know dependents before changing a model | Downstream lineage from model to tables, jobs, dashboards, apps `UC` | Impact analysis before change or retirement |
| Retire models no longer fit | Remove champion alias, set lifecycle tag `retired`, revoke EXECUTE; versions kept `ML` | Retirement is a recorded, reversible change |

**In this accelerator.** The harvester records the model's dependencies as `lineage_edges`
(`edge_type='model'`, from the `MLmodel` resources block via `readers.read_resources`) and surfaces
them on **Model detail**. `approved_use`, Gateway usage detection, and the retire workflow are
**convention / platform**; the accelerator's refresh **prunes** models that leave scope but does not
itself drive retirement.

## Outcome 2 — Risk-based approach

### 2.1 Model identification and inventory (§C.1)

Periodic surveys, triage, provisional rating and an accurate, evergreen inventory.

| What E-23 requires | How Databricks delivers (pillar) | Evidence for the examiner |
|---|---|---|
| Periodically survey for models | MLflow registry and experiment APIs (plus MLflow system tables †) list every experiment, run, registered model `ML` | A scheduled survey finds unregistered / shadow models |
| Surface GenAI and vendor use | Unity Gateway usage tables reveal every LLM and external provider in use, by principal `GW` | GenAI use cannot sit outside the inventory |
| Triage and assign a provisional rating | `risk_tier` tag required at registration (CI check), with a provisional value `UC` | No unrated model can be promoted |
| Accurate, evergreen, robustly controlled | The inventory is the registry itself; new versions appear automatically; prod writes go through a CI SP `UC` | No manual sync that can drift; every write audited |
| Updated promptly on change | Immutable versions; aliases and lifecycle tags record status `ML` | Version and status history per model |
| Retain decommissioned models | Retired versions, artifacts and lineage kept; Delta time travel retains training snapshots `ML` | Fallback / benchmark models remain reproducible |

**In this accelerator — the core.** The refresh job discovers all UC registered models in scope and
MLflow experiments tagged `mrm_in_scope=true`, and writes `model_inventory` (`registered_model_name`,
`model_version`, `champion_version`, `experiment_id`, `run_id`, `registration_status`). The
`registration` gap rule raises `warn` for a model with no registered name (`info` when known
experiment-only). The inventory is **evergreen** by construction (re-read each run; out-of-scope
models pruned). Surfaced on **Overview** (inventory + an unregistered-models view). Gateway usage
discovery of vendor/GenAI endpoints is **platform**, not harvested here.

### 2.2 Model risk rating (§C.2)

Rating from quantitative and qualitative factors, reviewed regularly and on triggers.

| What E-23 requires | How Databricks delivers (pillar) | Evidence for the examiner |
|---|---|---|
| Quantitative: size, growth, financial impact | Rating job computes exposure from portfolio tables, serving volume, downstream-lineage breadth `PLAT` | Rating inputs are reproducible SQL |
| Qualitative: complexity, data reliability, customer / regulatory impact | Data Classification flags PII via lineage; model flavor from MLflow; data-quality scores `UC` | Customer-data exposure detected automatically |
| Rating history kept and auditable | Ratings in a Delta table (time travel), mirrored to the `risk_tier` tag `UC` | Point-in-time rating for any past date |
| Re-assess on trigger events | Lakeflow Jobs triggered by new versions, table updates or monitor alerts re-run the rating `PLAT` | Event-driven re-rating with a run log |
| Negligible-risk exemption with approval | Exemption recorded as a tag value only the MRM group can assign `INST` | Exemptions and approvers are queryable |

**In this accelerator.** The harvester captures `model_type` (from version / registered-model / run
tags) into `model_inventory.model_type`; the `model_type` gap rule raises `info` when null, and the
rating itself is read from `details.risk_tier` when a tag exists. The **rating methodology and the
rating job** (exposure computation, re-rating triggers, exemptions) are **institution-owned** — see
**What the institution still owns**.

### 2.3 Risk management intensity (§C.3)

Rigour scales with the rating: review, documentation, approval, monitoring, usage limits.

| What E-23 requires | How Databricks delivers (pillar) | Evidence for the examiner |
|---|---|---|
| Review frequency / scope by tier | Scheduled review jobs whose cadence reads `risk_tier`; `next_review_date` tag written back `PLAT` | Overdue reviews show on the MRM dashboard |
| Documentation requirements by tier | Deployment job † blocks promotion until tier-required artifacts are logged `ML` | Documentation exists for every promoted version |
| Approval authority by tier | MLflow deployment-job approval task †; tier-1 needs MRM-committee approval `ML` | Approver identity on the version tag and audit log |
| Monitoring frequency / intensity by tier | Monitor refresh schedule and thresholds set per tier in bundle config `MON` | Monitoring configuration is code, reviewable |
| Usage limits and residual-risk controls | Per-tier rate limits, guardrails, endpoint permissions; ABAC on tier tags `GW` | Constraints enforced at runtime |

**In this accelerator.** The accelerator evidences the **presence** of monitoring (`monitoring`
dimension, see 3.6) which is one input to proportional rigour, but the per-tier **gates, cadences,
approvals and limits** are **platform (deployment jobs †) and institution** configuration, not
harvested.

## Outcome 3 — Full lifecycle governance

### 3.1 Lifecycle policies, controls and model rationale (§D.1 / D.2)

Consistent, risk-commensurate controls; documented rationale including AI/ML risks.

| What E-23 requires | How Databricks delivers (pillar) | Evidence for the examiner |
|---|---|---|
| Controls apply to all model types | One governance model for classic ML, GenAI, agents (UC functions as tools), vendor models `UC` | No ungoverned path into production |
| Independence and objectivity | Environment catalogs + role groups: developers cannot approve or alter registered versions `UC` | Separation of duties shown by grants and audit |
| Controls flexible for evolving tech | Controls as code in asset bundles (jobs, monitors, endpoints, policies) `PLAT` | Every control change is a reviewed pull request |
| Model rationale: purpose, scope, use case, risk | Rationale in model description, tags and the model-card artifact at registration `ML` | Rationale travels with each version |
| AI/ML: explainability, bias, ethics, privacy | Fairness/bias metrics in inference monitors; SHAP via MLflow; PII classification `MON` | Bias and privacy are measured, not asserted |

**In this accelerator.** Harvests `model_type` and `owner`; surfaces lineage and the gap scorecard
across every model type uniformly on the **E-23 coverage** tab. Rationale (model-card text), bias/SHAP
and independence/separation are **convention / platform** — the harvester does not ingest artifact
text.

### 3.2 Model data (§D.2 data)

Data that is accurate, representative, compliant, traceable and timely.

| What E-23 requires | How Databricks delivers (pillar) | Evidence for the examiner |
|---|---|---|
| Accurate / fit; outlier & missing-value checks | Lakeflow pipeline expectations (warn/drop/fail) and DQX; Lakehouse Monitoring profiles `PLAT` | Per-row quality metrics in the pipeline event log |
| Relevant and representative | Profile and drift comparison (KS, PSI, chi-squared) of training vs. baseline/production `MON` | Representativeness quantified per feature |
| Compliant with requirements | Data Classification auto-tags PII, feeding ABAC column masks; retention via table properties `UC` | PII use in training data visible and controlled |
| Traceable: lineage and provenance | Column-level lineage source→features→model; MLflow logs dataset and Delta version `UC` | Answers "what data fed this model?" for any version |
| Timely | Freshness and completeness checks with alerts † `MON` | Staleness incidents logged |
| Synthetic/proxy controls; controlled cleansing | Governed tag `data_provenance`; cleansing only in versioned pipelines `UC` | Provenance tag + lineage show every transform |

**In this accelerator.** The harvester reads the training run's `mlflow.log_input` datasets
(`readers.read_run` → `dataset_inputs`, with `delta_table_name` and context) and writes them as
`lineage_edges` with `edge_type='data'`, `provenance='native'`; the `data_lineage` gap rule raises
`warn` when a model has no data edge. Monitor liveness lands in `monitoring_snapshots`
(`source='monitor_profile'`/`'monitor_drift'`). Data Classification, expectations/DQX and the
provenance tag are **platform / convention**.

### 3.3 Model development (§D.2 development)

Clear, repeatable development with documentation, testing, explainability and performance criteria.

| What E-23 requires | How Databricks delivers (pillar) | Evidence for the examiner |
|---|---|---|
| Documentation: setup, assumptions, limits, methodology | MLflow logs params, git code version, environment, datasets; model-card artifact `ML` | Each version is reproducible from its run |
| Expert judgment and its effect | Overrides/assumptions logged as params/tags; human feedback as MLflow assessments `ML` | Judgment calls recorded, not implicit |
| Developer analyses and performance testing | `mlflow.evaluate` with validation thresholds vs. baseline; GenAI eval with LLM judges and scorers `ML` | Test results attached to the version |
| Explainability fit to purpose / autonomy | SHAP and feature importance for classic ML; MLflow Tracing for GenAI and agents `ML` | Explanation artifacts per version; full trace per GenAI decision |
| Repeatable, consistent practice | MLOps Stacks / bundle templates; Feature Engineering in UC for train-serve consistency `PLAT` | Same pipeline shape for every model |
| GenAI prompts under version control | MLflow Prompt Registry in UC †; LoggedModel versions each LLM app `ML` | Prompt version linked to each eval and trace |

**In this accelerator.** The harvester reads run `params`, `metrics`, `tags` and `dataset_inputs`
(`readers.read_run`) and, for agents, the latest MLflow GenAI evaluation run into
`monitoring_snapshots` with `source='genai_eval'`; the `eval_evidence` gap rule raises `high` when a
`model_type='agent'` model has no `genai_eval` snapshot. SHAP, model cards, prompt registry and
MLOps Stacks are **platform / convention** (not ingested as text).

### 3.4 Model review and approval (§D.2 review/approval)

Independent review that a model is properly specified and fit; documented approval.

| What E-23 requires | How Databricks delivers (pillar) | Evidence for the examiner |
|---|---|---|
| Review independent from development | Validators in their own group and catalog: read-only on dev artifacts, cannot modify registered versions `UC` | Independence by grants; registered versions immutable |
| Reproduce and challenge the model | Time travel + logged environment reproduce training; challenger runs compared in MLflow `ML` | Challenger vs. champion comparison retained |
| Review triggers: new, modified, breach, data change, schedule | New version starts the deployment job; monitor alerts open a review ticket; cron by tier `PLAT` | Each review traces to its trigger |
| Review data quality and third-party models | Lineage + quality reports; vendor LLMs evaluated on the same MLflow harness behind the Gateway `GW` | Vendor models challenged like internal ones |
| Approval with suitability / residual-risk rationale | Deployment-job approval task † gated on a version tag only approvers can set; rationale logged `ML` | Who approved, when and why, in the audit log |

**In this accelerator.** The `champion` alias (harvested as `model_inventory.champion_version` via
`readers.read_registry`) is the promotion signal; the `champion_alias` gap rule raises `warn` for a
registered model with no `champion` alias, surfaced on **Overview** / **Model detail**. The
**approval workflow, reviewer records and review triggers** are **platform (deployment jobs †) /
institution** — validation sign-off is not captured (see **What the institution still owns**).

### 3.5 Model deployment (§D.2 deployment)

Controlled deployment: dev/prod consistency, production testing, change control, operational risk.

| What E-23 requires | How Databricks delivers (pillar) | Evidence for the examiner |
|---|---|---|
| Dev/prod data consistency | Feature Engineering in UC + online feature serving; model signature enforced at serving `PLAT` | Train-serve skew prevented by design |
| Production testing | Deployment-job evaluation task † on production data; shadow/canary via traffic splitting `ML` | Pre-promotion test results per version |
| Documented procedures, approval hierarchy, change control | Deploy-code CI/CD with bundles; promotion is an audited alias change `PLAT` | Change record for every production change |
| Cyber / infra / operational risk assessment | Private Link, customer-managed keys, serverless egress controls (NCC), compliance security profile `PLAT` | Platform control evidence for TPRM |
| Exception handling and rollback | Revert the alias; Unity Gateway fallbacks route to a backup model; prior version kept warm `GW` | Rollback events recorded |

**In this accelerator.** The harvester reads the model's own **serving endpoint** and its **Unity
Gateway inference table** (`readers.read_serving` → `endpoint_name`, `inference_table`) into
`model_inventory`; a served model with no monitoring snapshots is escalated to `high` by the
`monitoring` rule. Deployment testing, change control, infra controls and rollback are **platform**.

### 3.6 Model monitoring and decommission (§D.2 monitoring/decommission)

Risk-based monitoring with thresholds, escalation and contingency; controlled retirement.

| What E-23 requires | How Databricks delivers (pillar) | Evidence for the examiner |
|---|---|---|
| Quantitative performance and drift by tier | Inference-table monitors: accuracy (with labels), KS, PSI, chi-squared, JS, custom metrics, per-tier schedule `MON` | Metric history per model version |
| Track usage, inputs, external dependencies | Unity Gateway usage system table †, input data-quality monitors, upstream lineage `GW` | Changes in usage and inputs visible |
| Breach thresholds, escalation, alerts | SQL alerts on monitor metric tables → email, Slack or webhook to ServiceNow/Jira `MON` | Breach-to-ticket trail |
| Contingency for unavailability / deterioration | Gateway fallbacks, traffic split to prior version, retained fallback model `GW` | Documented, testable fallback path |
| AI/ML: autonomy, re-parametrization, drift | Production monitoring with LLM judges on traces; guardrails; agent tools limited to UC-granted functions `ML` | Continuous quality scores on live GenAI traffic |
| Decommission: notify, retain, monitor downstream | Lineage impact analysis, then alias removal, `retired` tag, revoked grants; versions kept `UC` | Retirement record + post-retirement lineage checks |

**In this accelerator.** The harvester attributes **data-quality monitors** to a model through its
inference table or `mrm_monitored_tables` tag (`readers.read_monitor` via `w.data_quality`), writing
profile/drift liveness to `monitoring_snapshots`; the `monitoring` rule raises `high` (served, no
snapshots) / `warn` (registered, none) / `info`. GenAI quality lands as `source='genai_eval'`
(`eval_evidence`). Thresholds, SQL-alert escalation, fallbacks and the decommission workflow are
**platform / institution**.

---

## Appendix 1 — every inventory field, sourced

Where each OSFI model-inventory field lives on Databricks: **Native** = automatic · **Convention** =
tag/description standard · **Build** = assembled by a job. The final column names the
`model_inventory` column (or related registry object) the accelerator populates today, or marks the
field as **not harvested** (convention/manual).

| E-23 field | Where it lives | Type | In this accelerator |
|---|---|---|---|
| Model ID | UC three-level name + version | Native | `model_key`, `registered_model_name`, `model_version` |
| Name & description of use | Registered-model name + comment | Native | `use_case` (tag or name) |
| Model risk rating | Governed tag `risk_tier` | Convention | `details.risk_tier` when tagged |
| Model owner | UC OWNER (group) + `model_owner` tag | Native | `owner` |
| Model developer | Run user / version `created_by` | Native | from `run_id`; not a dedicated column |
| Model origin (internal / vendor) | `model_origin` tag; external endpoints | Convention | not harvested (convention tag) |
| Model version | Immutable versions + champion/challenger aliases | Native | `model_version`, `champion_version` |
| Production deployment date | Audit log / deployment-job run time | Native | not a column (`harvested_at` is harvest time) |
| Model reviewer | `reviewer` tag + audit | Convention | not harvested |
| Model approver | Approval tag + `system.access.audit` | Native | not harvested |
| Model dependencies | UC lineage: tables, features, functions, consumers | Native | `lineage_edges` (`model` edges) |
| Data sources & description | Lineage + MLflow logged datasets | Native | `lineage_edges` (`data` edges) |
| Approved uses | `approved_use` tag + grant list | Convention | not harvested |
| Limitations & exceptions | Model-card artifact + description | Convention | not harvested |
| Most recent review date | `last_review_date` tag | Convention | not harvested |
| Monitoring status | Monitor metric tables + status tag | Build | derived from `monitoring_snapshots` |
| Next review date | Computed from `risk_tier` cadence | Build | not harvested |

Of 17 fields, 9 are captured automatically, 6 need a tag standard, and 2 are computed by a scheduled
job. The accelerator populates the identity, ownership, versioning, dependency/data-source and
monitoring-status fields; the rating, origin, reviewer/approver, approved-use, limitations and
review-date fields are the institution's **convention** or **manual** inputs.

## MRM Registry app — coverage dimensions

The read-only MRM Registry app harvests E-23 evidence from native platform objects into one
inventory with gap scoring. Its ten coverage dimensions, with the **correct** E-23 numbering and the
`gaps/rules.py` dimension each maps to:

| App dimension | What it harvests | Source (pillar) | E-23 principle | Gap rule |
|---|---|---|---|---|
| Registered inventory | Name, version, `@champion` from the UC registry (MLflow client) | Models in UC `UC` | 2.1 | `registration` |
| Unregistered models | Experiment-only models found via tagged MLflow runs | Experiment tracking `ML` | 2.1 | `registration` (info) |
| Model type | `model_type` version tag drives complexity / tiering | Governed tags `UC` | 2.2 | `model_type` |
| Data & model lineage | `mlflow.log_input` datasets + the model's resources graph | Dataset tracking `ML` | 3.2 · App. 1 | `data_lineage` |
| Champion version | `@champion` alias set after validation evidences promotion | Aliases & version tags `ML` | 3.4 · 3.5 | `champion_alias` |
| Ownership | UC registered-model owner (Databricks SDK) | Ownership & privileges `UC` | 1.1 | `ownership` |
| Traditional monitoring | Profile and drift metric tables beside outputs | Drift & accuracy metrics `MON` | 3.6 | `monitoring` |
| GenAI monitoring | `mlflow.genai.evaluate` scorer metrics (safety, correctness) | LLM judges & scorers `ML` | 3.6 · 3.3 | `eval_evidence` |
| Serving evidence | Serving endpoint + Unity Gateway inference-table capture | Inference tables `GW` | 3.5 · 3.6 | feeds `monitoring` |
| Gap analysis | 7 evidence-gap rules per model, severity info / warn / high | Lakeflow Jobs `PLAT` | 1.2 · 2.3 (all) | all dimensions |

The gap rule definitions and severities live in `src/osfi_mrm/gaps/rules.py` (seven dimensions:
`registration`, `champion_alias`, `ownership`, `model_type`, `data_lineage`, `monitoring`,
`eval_evidence`). The scorecard view `mrm_scorecard` aggregates findings per model and is the primary
Genie / **Overview** surface.

## What the institution still owns

The platform supplies enforcement and evidence; these remain the institution's, and the accelerator
raises no findings for them:

- **MRM policy and risk appetite** (1.2) — governance decisions.
- **Risk-rating methodology** (2.2) — tags, lineage and metrics supply inputs; the scoring criteria
  and weights belong to the risk function.
- **Validation records and sign-off** (3.4) — approvals gate promotion, but validation findings,
  reviewer conclusions and committee sign-off usually live in a GRC system.
- **Re-validation scheduling** (2.3) — last/next review dates need a scheduled job or a GRC calendar;
  no native review-cadence object exists.
- **Remediation tracking** (3.6) — gap findings identify issues; owners, due dates and resolution
  status need a workflow tool (ServiceNow, Jira).
- **Residual-risk quantification** (2.3) — the platform evidences controls; quantifying residual risk
  after controls is institution-specific.

Databricks scores evidence gaps; whether a gap breaches tolerance is a policy decision for the MRM
function.

## Numbering to realign

`docs/e23-mapping.md` and `apps/mrm-registry/client/src/guidelines.tsx` currently use older `§P`
labels (e.g. monitoring under `§P3.1`, lineage under `§P2.3`, champion under `§P2.5`). The final
guideline numbers these 3.6, 3.2 and 3.4/3.5 respectively. This guide uses the final numbering; the
app's E-23 coverage tab and `e23-mapping.md` should be realigned to match before showing the app's
E-23 tab to a customer. (Not changed here — this guide only flags it.)

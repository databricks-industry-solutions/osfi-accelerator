# OSFI E-23 mapping

This page maps OSFI Guideline E-23 (2027) principles to the evidence the platform provides, the
registry columns that hold it, and the rule that flags its absence. The source of truth is the
rule pack `src/osfi_mrm/rules/packs/osfi_e23.yaml`; the app's Coverage tab reads the same rules
from the `rule_catalog` table. Principle numbers are the guideline's own (Outcomes 1–3,
Principles 1.1–3.6, Appendix 1).

This is evidence tooling, not a compliance determination. It shows what the platform can evidence;
whether that satisfies E-23 for your institution is a judgment for your model risk function.

## Evidence the accelerator checks (active rules)

| Principle | Evidence from the platform | Registry columns | Rule (dimension) and severity |
|---|---|---|---|
| 2.1 Identify and track all models (registered) | Unity Catalog registered models with version, `champion` alias, registration status | `model_inventory`: `registered_model_name`, `model_version`, `champion_version`, `registration_status` | `e23.inventory.registration` (`registration`): `warn` if the model has no registered name; `info` when it is known to be experiment-only |
| 2.1 Identify and track all models (unregistered) | MLflow experiments opted in with `mrm_in_scope=true`, so lightly governed models still appear | `model_inventory`: `experiment_id`, `run_id`, `registration_status=unregistered` | Same rule, `info` |
| Appendix 1: model developer, origin, deployment date | Developer: `mrm_developer` tag, else the version (or run) creator. Origin: `mrm_model_origin` tag, never guessed. Deployment date: `mrm_deployed_on` tag, else when the serving endpoint's live config last changed | `model_inventory.details`: `developer`, `origin`, `deployed_at` | Not a rule. The Model page's **E-23 Appendix 1 record** lists every Appendix 1 field and marks the missing ones |
| 1.1 Reporting structures and accountability (Appendix 1: model owner) | Model owner from Unity Catalog (or `mrm_owner` on experiment-only runs) | `model_inventory`: `owner` | `e23.inventory.owner` (`ownership`): `info` when null |
| 2.2 Model risk rating | `model_type` and risk tier (`mrm_risk_tier` or `model_materiality` tag) | `model_inventory`: `model_type`; `details.risk_tier` | `e23.risk_rating.model_type` (`model_type`): `info` when null |
| 3.2 Data suitable for the intended use | Dataset inputs logged with `mlflow.log_input` (native data edges); upstream models, endpoints and functions (asserted model edges) | `lineage_edges` | `e23.data.lineage` (`data_lineage`): `warn` when there is no `data` edge |
| 3.3 Development standards (GenAI) | MLflow GenAI evaluation scorer metrics (`*/mean`) from the agent's experiment | `monitoring_snapshots` (`source` = `genai_eval`) | `e23.development.genai_eval` (`eval_evidence`): `high` when `model_type` is `agent` and there is no `genai_eval` snapshot |
| 3.5 Deployment with change control | The `champion` alias and the version it resolves to, set by the MLOps workflow after review | `model_inventory`: `champion_version` | `e23.deployment.champion_alias` (`champion_alias`): `warn` for a registered model with no `champion` alias |
| 3.6 Model monitoring | Data-quality monitors attributed through the inference table or `mrm_monitored_tables`; profile and drift metric-table liveness; serving endpoint and AI Gateway inference table | `monitoring_snapshots`; `model_inventory`: `monitor_tables`, `endpoint_name`, `inference_table` | `e23.monitoring.snapshots` (`monitoring`): `high` if served with no snapshots; `warn` if registered with none; `info` otherwise |
| 3.6 Model decommission | A model that leaves scope (deleted, renamed, untagged, or its scope removed) is archived before it is purged: last inventory row, version history from `model_documentation`, declared dependencies from `lineage_edges` | `retired_models` (append only; never purged) | Not a rule: the record itself is the evidence. Shown under **Retired models** on the app's Overview |

## Sign-off rules (proposed)

These rules are in the pack with `status: proposed`. They are shown in the Coverage tab but raise
no findings until you set them to `active`, which you should do once reviewers and approvers are
recording decisions in the app (see [signoff.md](signoff.md)).

| Principle | Evidence | Rule (dimension) and severity |
|---|---|---|
| 3.4 Independent review and model approval | An approver decision of `approve` or `condition` for the served version | `e23.approval.current_version` (`approval`): `high` when a served version has none |
| 3.4 Independent review and model approval | No approver `reject` for the served version | `e23.approval.rejected` (`approval`): `high` when a served version was rejected |

## Not automated

These E-23 expectations are policy and people processes. The accelerator raises no findings for
them.

| Principle | Why it is not automated |
|---|---|
| 3.4 Review findings and conclusions | The review assessment itself (findings, recommendations, effective challenge) is a people process. The sign-off schema records its *outcome* (decision, conditions, approved uses, limitations); it does not judge the review. |
| 1.2 / 1.3 Risk appetite and appropriate use | The accelerator reports evidence gaps with risk-proportional severities but cannot judge whether they breach your defined tolerance. |
| 2.2 Risk-rating methodology | Tags and evidence supply inputs; the rating criteria and weights belong to the risk function. A sign-off decision records the *affirmed* rating. |
| 3.3 (partial) Design documentation | Conceptual soundness, assumptions, limitations and intended use are free-form content, so no deterministic rule checks them. The optional agentic pre-validation reads descriptions and notebook markdown against the guideline text and reports advisory verdicts ([agentic-evaluation.md](agentic-evaluation.md)); it raises no findings. |
| 3.4 (partial) Review scheduling | `signoff_decisions.next_review_date` and the `review_due` state in `signoff_status` cover the date once decisions are recorded; the review cadence policy is the institution's. |
| 3.6 (partial) Remediation tracking | `gap_findings` identifies gaps but does not track remediation owners, due dates or status. Use a workflow or GRC tool. |

To make one of these checkable, add a harvester that writes the evidence, add the field to the
evidence vocabulary, and add a rule; see [rule-packs.md](rule-packs.md).

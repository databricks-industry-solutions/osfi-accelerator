# OSFI E-23 mapping

This page maps OSFI Guideline E-23 principles to the evidence the platform provides, the registry
columns that hold it, and the gap rule that flags its absence. It mirrors
`apps/mrm-registry/client/src/guidelines.tsx` (`COVERAGE_ROWS` and `GAP_ROWS`), which is the source
of truth for the app's E-23 coverage tab; the rule column mirrors `src/osfi_mrm/gaps/rules.py`.

This is evidence tooling, not a compliance determination. It shows what the platform can evidence;
whether that satisfies E-23 for your institution is a judgment for your model risk function.

## Evidence the accelerator surfaces

| E-23 section / principle | Evidence from the platform | Registry columns | Gap dimension and severity rule |
|---|---|---|---|
| P2.1 Model identification and inventory (registered) | Unity Catalog registered models with version, `champion` alias, registration status, read through the MLflow client | `model_inventory`: `registered_model_name`, `model_version`, `champion_version`, `registration_status` | `registration`: `warn` if the model has no registered name (`info` when the model is known to be experiment-only) |
| P2.1 Model identification and inventory (unregistered) | MLflow experiments opted in with `mrm_in_scope=true`, so lightly governed models still appear | `model_inventory`: `experiment_id`, `run_id`, `registration_status=unregistered` | Same `registration` rule, `info` severity |
| P2.2 Model complexity assessment | `model_type` (classifier, simulation, agent, glm) from version, registered-model or run tags | `model_inventory`: `model_type`; `details.risk_tier` | `model_type`: `info` when null |
| P2.3 Model development, data inputs | Dataset inputs logged with `mlflow.log_input` (native data edges); upstream models, endpoints and Unity Catalog functions (asserted model edges) | `lineage_edges`: `edge_type`, `target`, `provenance`, `context` | `data_lineage`: `warn` when there is no `data` edge |
| P2.5 Model review and change management | The `champion` alias and the version it resolves to, set by the MLOps workflow after validation | `model_inventory`: `champion_version` | `champion_alias`: `warn` for a registered model with no `champion` alias |
| P1.1 Governance, accountability | Model owner from Unity Catalog (or `mrm_owner` on experiment-only runs) | `model_inventory`: `owner` | `ownership`: `info` when null |
| P3.1 Performance monitoring (traditional) | Data-quality monitors attributed to the model through its inference table or `mrm_monitored_tables`; profile and drift metric-table liveness | `monitoring_snapshots` (`source` = `monitor_profile` / `monitor_drift`); `model_inventory.monitor_tables` | `monitoring`: `high` if the model is served but has no snapshots; `warn` if registered but none; `info` otherwise |
| P3.1 Performance monitoring (AI / GenAI) | MLflow GenAI evaluation scorer metrics (`*/mean`) from the agent's experiment | `monitoring_snapshots` (`source` = `genai_eval`) | `eval_evidence`: `high` when `model_type` is `agent` and there is no `genai_eval` snapshot |
| P3.1 Deployment evidence | Serving endpoint and AI Gateway inference table | `model_inventory`: `endpoint_name`, `inference_table` | Feeds the `monitoring` severity above |
| All principles: evidence gap analysis | Derived from inventory, lineage and monitoring rows | `gap_findings`; `mrm_scorecard` view | Seven dimensions: `registration`, `champion_alias`, `ownership`, `model_type`, `data_lineage`, `monitoring`, `eval_evidence`; severities `info` < `warn` < `high` |

The evidence columns are described in [architecture.md](architecture.md#registry-schema).

## Not automated

These E-23 expectations are policy and people processes. The accelerator does not evidence them
and does not raise findings for them.

| E-23 section / principle | Why it is not automated |
|---|---|
| P2.4 Independent model validation | Validation findings, sign-off records and issue tracking are policy and people processes, usually held in a GRC or document-management system. The platform surfaces model metadata to support validation but does not capture conclusions, reviewer identity or sign-off dates. |
| P1.2 / P1.3 Model risk appetite and policy | The accelerator reports evidence gaps with risk-proportional severities, but cannot judge whether they breach your institution's defined tolerance. That is a governance decision. |
| P2.3 (partial) Model design documentation | Conceptual soundness, key assumptions, known limitations and intended use are free-form content. The harvester collects params, metrics and lineage but does not ingest artifact text such as model cards. |
| P2.5 (partial) Re-validation scheduling | The platform does not track last validation date, re-validation frequency or upcoming review schedules. |
| P3.3 Remediation and action plans | `gap_findings` identifies evidence gaps but does not track remediation plans, owners, due dates or resolution status. Use a workflow or GRC tool. |

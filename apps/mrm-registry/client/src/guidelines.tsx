/**
 * guidelines.tsx — Static OSFI E-23 coverage and gap data for the mrm-registry app.
 * Content mirrors the harvester and gap rules in src/osfi_mrm (see docs/e23-mapping.md).
 *
 * RULING: This file is the single source of truth for all E-23 content.
 * Keep the prose in step with docs/e23-mapping.md and the code.
 */

export interface CoverageRow {
  dimension_key: string;
  e23_section: string;
  e23_principle: string;
  what_we_surface: string;
  data_origin: string;
  harvest_mechanism: string;
}

export interface GapRow {
  e23_section: string;
  e23_principle: string;
  why_not_automated: string;
}

export const COVERAGE_ROWS: CoverageRow[] = [
  {
    dimension_key: "inventory_registered",
    e23_section: "§P2.1",
    e23_principle: "Model Identification & Inventory",
    what_we_surface:
      "Registered model name, version, @champion alias, registration status",
    data_origin:
      "Unity Catalog Model Registry, read via the MLflow Client API (get_registered_model, get_model_version_by_alias)",
    harvest_mechanism:
      "osfi_mrm.harvest.readers.read_registry() resolves each UC-registered model in scope; stored in the registry's model_inventory table",
  },
  {
    dimension_key: "inventory_unregistered",
    e23_section: "§P2.1",
    e23_principle: "Model Identification & Inventory",
    what_we_surface:
      "Experiment-only (unregistered) models: MLflow experiments opted in with the mrm_in_scope=true tag, harvested from their latest finished run",
    data_origin:
      "MLflow experiments tagged mrm_in_scope=true (and their runs) by the data-science workflow at logging time",
    harvest_mechanism:
      "osfi_mrm.discovery.discover() unions UC-registered models with opted-in experiments (a registered model wins over an experiment sharing its run or experiment) so lightly-governed models appear in inventory",
  },
  {
    dimension_key: "model_type",
    e23_section: "§P2.2",
    e23_principle: "Model Complexity Assessment",
    what_we_surface:
      "model_type (classifier, simulation, agent, glm…) — informs risk tier and complexity rating",
    data_origin:
      "UC model version tag mrm_model_type (plain model_type as fallback), set by the modelling workflow at mlflow.log_model time; falls back to registered-model tag then MLflow run tag",
    harvest_mechanism:
      "osfi_mrm.harvest.readers.read_registry() reads version + registered-model tags; E-23 gap fires when model_type is null",
  },
  {
    dimension_key: "data_lineage",
    e23_section: "§P2.3",
    e23_principle: "Model Development — Data Inputs",
    what_we_surface:
      "Lineage edges: model→data edges (native, from mlflow.log_input) and model→model / model→tool edges (asserted, from the mrm_upstream_models tag and the model's resources graph)",
    data_origin:
      "MLflow dataset_inputs on training runs; UC model version resources block (LLM endpoints, UC functions); mrm_upstream_models run/model tag",
    harvest_mechanism:
      "osfi_mrm.harvest.readers.read_run() extracts dataset_inputs; read_resources() downloads the MLmodel artifact and parses the resources block; stored in the registry's lineage_edges table with a provenance flag (native vs asserted)",
  },
  {
    dimension_key: "champion_version",
    e23_section: "§P2.5",
    e23_principle: "Model Review & Change Management",
    what_we_surface:
      "@champion alias and the version it resolves to — indicates which version is production-promoted and that a formal promotion review occurred",
    data_origin:
      "UC Model Registry alias, set by the MLOps workflow post-validation via MlflowClient.set_registered_model_alias",
    harvest_mechanism:
      "osfi_mrm.harvest.readers.read_registry() resolves the alias; E-23 gap fires when no @champion alias is set (model may not have been formally reviewed/promoted)",
  },
  {
    dimension_key: "ownership",
    e23_section: "§P1.1",
    e23_principle: "Model Risk Governance — Accountability",
    what_we_surface:
      "Model owner identity (owner field) — identifies the accountable party for each in-scope model",
    data_origin:
      "Unity Catalog Model Registry owner, read via the Databricks SDK registered_models.get() (not available via the MLflow Client)",
    harvest_mechanism:
      "osfi_mrm.harvest.readers.read_registry(client, name, w=w) fetches owner via the UC Models SDK; E-23 gap fires when owner is null",
  },
  {
    dimension_key: "monitoring_traditional",
    e23_section: "§P3.1",
    e23_principle: "Model Performance Monitoring",
    what_we_surface:
      "Lakehouse Monitoring profile and drift metric tables attached to model outputs — statistical distribution monitoring and drift detection",
    data_origin:
      "Databricks data-quality monitoring (Lakehouse Monitoring); the monitor on each table reports its own profile and drift metric tables",
    harvest_mechanism:
      "osfi_mrm.harvest.readers.read_monitor() calls the data-quality monitor API directly on the model's own tables only: the serving endpoint's inference table and the fully qualified tables declared in the model's mrm_monitored_tables tag (any schema). A table without a monitor is not credited. Liveness row counts of the metric tables are stored in the registry's monitoring_snapshots table (source=monitor_profile/monitor_drift)",
  },
  {
    dimension_key: "monitoring_genai",
    e23_section: "§P3.1",
    e23_principle: "Model Performance Monitoring — AI/GenAI",
    what_we_surface:
      "MLflow GenAI evaluation scorer metrics (e.g. stays_advisory/mean, correctness/mean, safety/mean, grounded_in_registry/mean) — behavioural quality evidence for generative models",
    data_origin:
      "MLflow GenAI evaluation runs (mlflow.genai.evaluate()) in the model's experiment, identified by scorer metrics keyed */mean",
    harvest_mechanism:
      "osfi_mrm.harvest.harvest searches the model's experiment for a run whose metric names contain /mean; gated on model_type='agent'; stored in the registry's monitoring_snapshots table (source=genai_eval)",
  },
  {
    dimension_key: "serving_evidence",
    e23_section: "§P3.1",
    e23_principle: "Model Performance Monitoring — Deployment Evidence",
    what_we_surface:
      "Serving endpoint name and AI-Gateway inference table — confirms the model is deployed and that request/response traces are captured",
    data_origin:
      "Databricks Model Serving endpoint API; AI-Gateway inference_table_config",
    harvest_mechanism:
      "osfi_mrm.harvest.readers.endpoint_index() + read_serving() via the Databricks SDK; stored in the registry's model_inventory table",
  },
  {
    dimension_key: "gap_analysis",
    e23_section: "§E-23 (all principles)",
    e23_principle: "MRM Evidence Gap Analysis",
    what_we_surface:
      "7 E-23 evidence-gap dimensions computed per model: registration, champion_alias, ownership, model_type, data_lineage, monitoring, eval_evidence — each with a risk-proportional severity (info/warn/high)",
    data_origin:
      "Derived from the harvested model_inventory, lineage_edges, and monitoring_snapshots rows — not a raw platform source",
    harvest_mechanism:
      "osfi_mrm.gaps.rules.analyze_model() applies the OSFI E-23 gap rules to each harvested record; results stored in the registry's gap_findings table",
  },
];

export const GAP_ROWS: GapRow[] = [
  {
    e23_section: "§P2.4",
    e23_principle: "Independent Model Validation",
    why_not_automated:
      "E-23 requires formal independent validation before production deployment and on material changes. Validation findings, sign-off records, and issue tracking are policy/people processes. The platform surfaces model metadata (inputs, outputs, performance) to support validation but does not capture validation conclusions, reviewer identity, or sign-off dates. These are typically maintained in a separate GRC or document-management system.",
  },
  {
    e23_section: "§P1.2 / §P1.3",
    e23_principle: "Model Risk Appetite & Policy",
    why_not_automated:
      "E-23 requires institutions to define a model risk appetite and policy, including risk tolerance thresholds and controls. The platform surfaces evidence gaps with risk-proportional severities, but cannot automatically assess whether those gaps breach the institution's defined tolerance levels — that judgment is a governance/policy decision.",
  },
  {
    e23_section: "§P2.3 (partial)",
    e23_principle: "Model Design Documentation",
    why_not_automated:
      "Beyond MLflow params/metrics/lineage, E-23 expects conceptual-soundness documentation: key assumptions, known limitations, and intended-use statements. The platform harvests quantitative evidence (params, metrics, data lineage) but does not surface free-form model-card or design-document content. MLflow run artifacts can carry such documentation, but the harvester does not ingest artifact text.",
  },
  {
    e23_section: "§P2.5 (partial)",
    e23_principle: "Re-validation Scheduling",
    why_not_automated:
      "E-23 requires periodic re-validation on a risk-proportionate basis. The platform does not track the last formal validation date, re-validation frequency, or upcoming review schedules for each model.",
  },
  {
    e23_section: "§P3.3",
    e23_principle: "Remediation & Action Plans",
    why_not_automated:
      "E-23 requires that identified model risk issues are tracked, assigned, and resolved with documented timelines. The gap_findings table identifies evidence gaps, but does not track remediation plans, owner assignments, due dates, or resolution status. Full issue management requires a separate workflow or GRC tool.",
  },
];

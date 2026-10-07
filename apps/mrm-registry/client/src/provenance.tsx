/**
 * provenance.tsx — Static data-provenance map for the MRM Registry app.
 *
 * Each entry documents where a displayed value was harvested from —
 * the source system, the concrete source object (table / registry /
 * endpoint), and a one-line description of how the MRM tooling pulled
 * it. This is static descriptive metadata accurate to the harvester
 * design; it is NOT a runtime query.
 *
 * Keys (RULING A) are stable identifiers consumed by ProvenanceHover
 * in the Overview and ModelDetail views. Add keys here only; do not
 * remove or rename existing ones without updating all call-sites.
 */

export interface ProvenanceEntry {
  /** The system or layer that owns the authoritative copy of the data. */
  sourceSystem: string;
  /** The concrete table, view, tag, endpoint, or derived expression. */
  sourceObject: string;
  /** One-line description of how the MRM harvester pulled this value. */
  howHarvested: string;
  /**
   * Optional OSFI E-23 guideline reference. Present only for fields that
   * directly address a regulatory evidence requirement. Absent for harvest
   * metadata and administrative identifiers.
   */
  guideline?: { section: string; description: string };
}

export const PROVENANCE: Record<string, ProvenanceEntry> = {
  /* ── Scorecard section ───────────────────────────────────────────── */
  scorecard: {
    sourceSystem: "Unity Catalog",
    sourceObject: "mrm_scorecard",
    howHarvested:
      "MRM harvester joins model_inventory with the OSFI E-23 gap rollup and writes the result to this UC view.",
    guideline: {
      section: "§P2.1",
      description:
        "Every in-scope model must be identifiable and tracked in a model inventory.",
    },
  },

  /* ── KPI tiles ───────────────────────────────────────────────────── */
  kpi_models_tracked: {
    sourceSystem: "Unity Catalog",
    sourceObject: "mrm_scorecard",
    howHarvested:
      "Count of distinct models present in the MRM scorecard view, assembled by the MRM harvester.",
    guideline: {
      section: "§P2.1",
      description:
        "Every in-scope model must be identifiable and tracked in a model inventory.",
    },
  },
  kpi_models_with_gaps: {
    sourceSystem: "Unity Catalog",
    sourceObject: "mrm_scorecard",
    howHarvested:
      "Count of models with at least one open OSFI E-23 gap, as computed by the MRM harvester and stored in the scorecard view.",
    guideline: {
      section: "§P2.1",
      description:
        "Every in-scope model must be identifiable and tracked in a model inventory.",
    },
  },
  kpi_high: {
    sourceSystem: "Derived — MRM Harvester",
    sourceObject: "gap_findings",
    howHarvested:
      "Count of High-severity gaps produced by the OSFI E-23 gap-analysis rules applied to harvested model evidence.",
    guideline: {
      section: "§E-23 P2.1–P3.1",
      description:
        "Gap analysis evaluates the completeness of E-23 evidence across identification, development, and monitoring dimensions.",
    },
  },
  kpi_warn: {
    sourceSystem: "Derived — MRM Harvester",
    sourceObject: "gap_findings",
    howHarvested:
      "Count of Warn-severity gaps produced by the OSFI E-23 gap-analysis rules applied to harvested model evidence.",
    guideline: {
      section: "§E-23 P2.1–P3.1",
      description:
        "Gap analysis evaluates the completeness of E-23 evidence across identification, development, and monitoring dimensions.",
    },
  },
  kpi_info: {
    sourceSystem: "Derived — MRM Harvester",
    sourceObject: "gap_findings",
    howHarvested:
      "Count of Info-severity gaps produced by the OSFI E-23 gap-analysis rules applied to harvested model evidence.",
    guideline: {
      section: "§E-23 P2.1–P3.1",
      description:
        "Gap analysis evaluates the completeness of E-23 evidence across identification, development, and monitoring dimensions.",
    },
  },

  /* ── Severity chart ──────────────────────────────────────────────── */
  severity_chart: {
    sourceSystem: "Derived — MRM Harvester",
    sourceObject: "gap_findings",
    howHarvested:
      "Gap counts by severity level, derived by the OSFI E-23 gap-analysis rules over harvested evidence and written to gap_findings.",
    guideline: {
      section: "§E-23 P2.1–P3.1",
      description:
        "Gap analysis evaluates the completeness of E-23 evidence across identification, development, and monitoring dimensions.",
    },
  },

  /* ── Gap Findings table ──────────────────────────────────────────── */
  gap_findings: {
    sourceSystem: "Derived — MRM Harvester",
    sourceObject: "gap_findings",
    howHarvested:
      "Each row is an OSFI E-23 gap produced by the harvester's gap-analysis rules applied to the harvested model evidence.",
    guideline: {
      section: "§E-23 P2.1–P3.1",
      description:
        "Gap analysis evaluates the completeness of E-23 evidence across identification, development, and monitoring dimensions.",
    },
  },

  /* ── Model Lineage table ─────────────────────────────────────────── */
  lineage: {
    sourceSystem: "MLflow",
    sourceObject: "Run dataset_inputs; mrm_upstream_models tag; logged resources graph",
    howHarvested:
      "Model→data edges from mlflow.log_input dataset_inputs; model→model and tool edges from the mrm_upstream_models tag and the logged resources graph.",
    guideline: {
      section: "§P2.3",
      description:
        "Data inputs to models must be documented to assess model development soundness.",
    },
  },

  /* ── Monitoring table ────────────────────────────────────────────── */
  monitoring: {
    sourceSystem: "Lakehouse Monitoring / MLflow",
    sourceObject: "Lakehouse Monitoring profile & drift metric tables; MLflow GenAI evaluation run scorer metrics",
    howHarvested:
      "Drift and profile metrics from Lakehouse Monitoring; GenAI quality metrics from MLflow evaluation run scorer results.",
    guideline: {
      section: "§P3.1",
      description:
        "In-scope models require ongoing performance monitoring appropriate to their risk tier.",
    },
  },

  /* ── Model inventory fields ──────────────────────────────────────── */
  inv_registration_status: {
    sourceSystem: "Unity Catalog Model Registry (derived)",
    sourceObject: "run.registration_status tag",
    howHarvested:
      "Derived: 'registered' if the model is present in the UC Model Registry, else 'unregistered' (sourced from the run's registration_status tag).",
    guideline: {
      section: "§P2.1",
      description:
        "Models must be identified and inventoried; unregistered production models are an inventory gap.",
    },
  },
  inv_model_type: {
    sourceSystem: "MLflow",
    sourceObject: "Tag: mrm_model_type (UC model version, model or run)",
    howHarvested:
      "Read from the model_type tag at version- or registered-model level via the MLflow Tracking API.",
    guideline: {
      section: "§P2.2",
      description:
        "Model type informs risk tiering and the appropriate level of validation and oversight.",
    },
  },
  inv_champion_version: {
    sourceSystem: "Unity Catalog Model Registry",
    sourceObject: "@champion alias",
    howHarvested:
      "The model version carrying the @champion alias, resolved via the MLflow Client API against the UC Model Registry.",
    guideline: {
      section: "§P2.5",
      description:
        "A promoted @champion alias evidences a formal model review and production-promotion step.",
    },
  },
  inv_endpoint_name: {
    sourceSystem: "Databricks Model Serving",
    sourceObject: "Serving endpoint name",
    howHarvested:
      "The Databricks Model Serving endpoint configured to serve this model, harvested via the Serving Endpoints API.",
    guideline: {
      section: "§P3.1",
      description:
        "Deployed models must be subject to ongoing performance monitoring.",
    },
  },
  inv_inference_table: {
    sourceSystem: "Databricks Model Serving",
    sourceObject: "AI Gateway inference-table configuration",
    howHarvested:
      "The inference table destination configured on the model's serving endpoint AI Gateway, harvested via the Serving Endpoints API.",
    guideline: {
      section: "§P3.1",
      description:
        "Inference traces support post-deployment monitoring and auditability.",
    },
  },
  inv_owner: {
    sourceSystem: "Unity Catalog",
    sourceObject: "UC registered-model metadata",
    howHarvested:
      "The owner field from UC registered-model metadata, or derived from the model's schema and registration.",
    guideline: {
      section: "§P1.1",
      description:
        "Clear model ownership ensures accountability for ongoing management and risk mitigation.",
    },
  },
  inv_use_case: {
    sourceSystem: "Unity Catalog",
    sourceObject: "UC registered-model metadata",
    howHarvested:
      "Derived from the model's schema and registration metadata in the UC Model Registry.",
  },
  inv_harvested_at: {
    sourceSystem: "MRM Harvester",
    sourceObject: "Harvester run timestamp",
    howHarvested:
      "The timestamp of the MRM harvester run that produced the current record in the registry.",
  },
};

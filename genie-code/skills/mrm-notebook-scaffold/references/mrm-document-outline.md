# MRM document outline

The standard order of a model-documentation notebook. It is regime-agnostic: map the guideline's
sections onto it, and cite the guideline's own anchors in each section. The E-23 column shows the
mapping for OSFI Guideline E-23 (2027) as a worked example.

| # | Section | What it must evidence | E-23 example |
|---|---|---|---|
| 1 | Purpose, scope and intended use | The business problem, the decision the model informs, the population, the approved uses and the uses it is not for, the owner and stakeholders, and the guidelines that apply | 1.3, 3.1 (model design: rationale and purpose) |
| 2 | Materiality and risk rating | The declared materiality and complexity, how the risk rating was reached, and the intensity of governance it triggers | 2.2, 2.3 |
| 3 | Data | Sources and lineage, representativeness of the target population, the time period, quality checks (missing values, outliers, consistency), cleansing, proxies or synthetic data, privacy and ethics | 3.2 |
| 4 | Methodology | The technique and why it suits the purpose, alternatives considered and why they were rejected, feature engineering and selection, hyperparameter search | 3.1, 3.3 |
| 5 | Performance testing | Holdout and out-of-time results, discrimination and calibration, stability, benchmarks against simpler or challenger models, sensitivity | 3.3 |
| 6 | Assumptions and limitations | Key assumptions, known weaknesses, conditions under which the model should not be used, compensating controls | 3.3, 3.4 (model approval with limitations) |
| 7 | Explainability and fairness | Global and local explanations, protected or proxy attributes, outcome disparities, human oversight | 3.1 (AI/ML considerations), 1.3 |
| 8 | Implementation | Registration, version and alias, serving, change control, reproducibility (code, data and environment versions) | 3.5 |
| 9 | Ongoing monitoring | Metrics, thresholds and frequency, drift and data-quality monitors, triggers for review or retraining, decommissioning | 3.6 |
| 10 | Review and approval | **Later stage**: the independent review and approval are recorded in sign-off, not by the developer. Leave as a placeholder | 3.4 |

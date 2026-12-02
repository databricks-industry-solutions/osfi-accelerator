"""The written documentation the credit PD sample registers alongside the model.

The registry harvests three descriptions: the registered model's (purpose and intended use), the
version's (what this version is and how it performed) and the training run's
(``mlflow.note.content``: methodology and results). Writing them as Markdown here keeps the
sample's evidence pack complete, so the pre-validation agent has something real to assess. The
other samples deliberately leave them empty, to show the contrast.

Figures in the text come from the metrics computed at training time; nothing is hard-coded.
"""

from __future__ import annotations

MODEL_DESCRIPTION = """\
**Retail credit probability of default (PD) classifier — synthetic sample.**

*Purpose.* Estimates the 12-month probability that a retail loan defaults. Its PD informs credit
adjudication (approve, refer or decline) and expected-credit-loss staging for the retail lending
portfolio. It is not approved for pricing, collections or any non-retail portfolio.

*Owner.* Retail credit risk analytics. *Users.* Credit adjudication and the ECL team.

*Materiality.* HIGH: it informs lending decisions about individuals across the whole retail book.
*Complexity.* MEDIUM: a gradient-boosted tree ensemble on six tabular features. Together these
give the governance risk tier `tier_1`.

*Data.* Loans joined to applicant attributes (`features_engineered`). All data in this sample is
synthetic.

*Review.* An independent model review has been requested (`mrm_review_status = REQUESTED`)."""


def version_description(metrics: dict) -> str:
    m = metrics
    return (
        "**Initial version.** XGBoost classifier trained on 80% of `features_engineered`, "
        "stratified on the default label, and evaluated on the 20% holdout.\n\n"
        f"*Holdout performance.* AUC {m['holdout_auc']:.3f}, KS {m['holdout_ks']:.3f}, "
        f"Brier score {m['holdout_brier']:.3f}; mean predicted PD {m['holdout_mean_pd']:.3f} "
        f"against an observed default rate of {m['holdout_default_rate']:.3f}. Score stability "
        f"between train and holdout: PSI {m['psi_train_vs_holdout']:.3f}.\n\n"
        "*Known limitations.* Trained on synthetic data with no economic cycle, so out-of-time "
        "and stressed performance are not evidenced. Calibration must be confirmed on the "
        "production population before the PD is used for ECL."
    )


def run_description(params: dict, metrics: dict) -> str:
    m = metrics
    fairness = (
        f"An illustrative disparity check on the synthetic `applicant_group` attribute (not a "
        f"feature) gives a predicted-default-rate ratio of "
        f"{m['illustrative_disparity_ratio']:.2f} (1.00 = parity)."
        if "illustrative_disparity_ratio" in m else
        "No disparity check was possible: the group attribute was not available."
    )
    return f"""\
### Methodology
Gradient-boosted trees (XGBoost; `{params}`) on six features: loan amount, term, interest rate,
credit score, monthly payment and loan-to-income. Logistic regression was the benchmark considered;
boosted trees were kept for their ability to capture the non-linear credit-score effect without
manual binning, at the cost of lower transparency (mitigated by feature importance and SHAP
review).

### Data
Training input `features_engineered` is logged as the run's dataset input (lineage). The split is
80/20, stratified on `default_label`, with a fixed seed so the run can be reproduced.

### Results
| Metric | Train | Holdout |
|---|---|---|
| AUC | {m['train_auc']:.3f} | {m['holdout_auc']:.3f} |
| KS | | {m['holdout_ks']:.3f} |
| Brier | | {m['holdout_brier']:.3f} |

Train-to-holdout PSI of the scores is {m['psi_train_vs_holdout']:.3f}. {fairness}

### Assumptions and limitations
Applicant behaviour is assumed stationary; the synthetic data has no cycle or policy changes. The
model must not be used for applicants outside the retail population it was trained on.
"""

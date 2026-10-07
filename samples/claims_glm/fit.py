"""Poisson claim-frequency GLM (statsmodels) + MLflow logging (experiment-only)."""
import numpy as np
import pandas as pd

FORMULA = "claim_count ~ C(age_band) + C(region) + C(vehicle_class)"


def fit_frequency_glm(pdf: pd.DataFrame):
    import statsmodels.api as sm
    import statsmodels.formula.api as smf

    return smf.glm(
        FORMULA,
        data=pdf,
        family=sm.families.Poisson(),               # log link is the default
        exposure=np.asarray(pdf["exposure_years"]),  # raw policy-years (valid with log link)
    ).fit()


def log_glm_run(res, pdf: pd.DataFrame, dataset, experiment: str) -> str:
    """Log the fitted GLM to MLflow as an UNREGISTERED experiment run. Returns run_id.

    Deliberately does not call set_registry_uri or pass registered_model_name.
    Tags the run registration_status=unregistered for downstream governance queries.
    """
    import json

    import mlflow

    from claims_glm.rating import portfolio_loss_ratio

    mlflow.set_experiment(experiment)
    mlflow.set_experiment_tag("mrm_in_scope", "true")
    loss_ratio = portfolio_loss_ratio(
        float(pdf["total_claim_amount"].sum()),
        float((pdf["annual_premium"] * pdf["exposure_years"]).sum()),
    )
    with mlflow.start_run(run_name="poisson_freq_glm") as run:
        mlflow.log_input(dataset, context="training")
        mlflow.log_params({
            "family": "Poisson", "link": "log", "formula": FORMULA,
            "exposure_var": "exposure_years", "n_obs": len(pdf),
            "n_params": int(res.df_model) + 1,
        })
        mlflow.log_metrics({
            "deviance": float(res.deviance),
            "null_deviance": float(res.null_deviance),
            "aic": float(res.aic),
            "log_likelihood": float(res.llf),
            "mcfadden_r2": float(res.pseudo_rsquared(kind="mcf")),
            "pearson_chi2": float(res.pearson_chi2),
            "loss_ratio": loss_ratio,
        })
        mlflow.set_tags({
            "mrm_use_case": "claims_frequency",
            "mrm_model_type": "glm",
            "osfi.guideline": "E-23",
            "registration_status": "unregistered",
        })
        mlflow.log_text(str(res.summary()), "model_summary.txt")
        mlflow.log_text(
            json.dumps({
                "params": {k: float(v) for k, v in res.params.items()},
                "pvalues": {k: float(v) for k, v in res.pvalues.items()},
            }, indent=2),
            "coefficients.json",
        )
        mlflow.statsmodels.log_model(res, name="poisson_freq_glm", remove_data=True)
        return run.info.run_id

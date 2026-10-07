"""Upstream claim-severity model (Gamma GLM) — trained, UC-registered, and scored."""
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import GammaRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

SEVERITY_FEATURES = ["avg_sum_insured", "line_of_business", "policy_age_years"]
SEVERITY_TARGET = "claim_amount"


def train_severity(pdf: pd.DataFrame) -> Pipeline:
    """Fit a Gamma GLM with OneHot LOB encoding on `pdf`.

    Args:
        pdf: Pandas DataFrame with columns SEVERITY_FEATURES + SEVERITY_TARGET.

    Returns:
        Fitted sklearn Pipeline (ColumnTransformer → GammaRegressor).
    """
    pre = ColumnTransformer(
        [("lob", OneHotEncoder(handle_unknown="ignore", sparse_output=False), ["line_of_business"])],
        remainder="passthrough",
    )
    pipe = Pipeline([("pre", pre), ("glm", GammaRegressor(max_iter=500))])
    pipe.fit(pdf[SEVERITY_FEATURES], pdf[SEVERITY_TARGET].to_numpy())
    return pipe


def register_and_score(
    model: Pipeline,
    pdf: pd.DataFrame,
    spark,
    uc_model_name: str,
    table: str,
    experiment: str,
    scored_table: str,
) -> None:
    """Register the severity model to UC and write scored predictions for the simulator.

    Logs a training run with `log_input` lineage, registers to UC, sets `@champion`,
    then scores all policies and writes `scored_table` with columns:
      - policy_id
      - expected_claim_count
      - predicted_severity  (floored at 1e-6; the sim takes its log)

    Args:
        model: Fitted Pipeline from `train_severity`.
        pdf: Full policies_features Pandas DataFrame (all rows scored).
        spark: Active SparkSession (notebook-provided).
        uc_model_name: UC three-part model name, e.g. ``catalog.schema.claim_severity``.
        table: Fully-qualified Delta table used for training (for lineage).
        experiment: MLflow experiment path, e.g. ``"<workspace_dir>/experiments/capital_sim_severity"``.
        scored_table: Fully-qualified output table, e.g. ``catalog.schema.severity_predictions``.
    """
    import mlflow
    from mlflow.models import infer_signature
    from mlflow.tracking import MlflowClient

    mlflow.set_registry_uri("databricks-uc")
    mlflow.set_experiment(experiment)

    with mlflow.start_run(run_name="gamma_glm_severity"):
        dataset = mlflow.data.from_spark(
            spark.table(table), table_name=table, targets=SEVERITY_TARGET
        )
        mlflow.log_input(dataset, context="training")

        preds = model.predict(pdf[SEVERITY_FEATURES])
        sig = infer_signature(pdf[SEVERITY_FEATURES], preds)
        info = mlflow.sklearn.log_model(
            model,
            name="model",  # MLflow 3: use name=, not artifact_path
            signature=sig,
            input_example=pdf[SEVERITY_FEATURES].head(3),
            registered_model_name=uc_model_name,
            # ColumnTransformer with remainder="passthrough" produces this internal
            # sklearn type; skops requires it be explicitly trusted at save time.
            skops_trusted_types=["sklearn.compose._column_transformer._RemainderColsList"],
        )

    client = MlflowClient(registry_uri="databricks-uc")
    client.set_registered_model_alias(uc_model_name, "champion", info.registered_model_version)
    client.set_registered_model_tag(uc_model_name, "mrm_use_case", "capital_sim")
    client.set_registered_model_tag(uc_model_name, "mrm_model_type", "regressor")

    # Score all policies — upstream output table asserted by the simulation for lineage
    scored = pdf[["policy_id", "expected_claim_count"]].copy()
    scored["predicted_severity"] = np.maximum(model.predict(pdf[SEVERITY_FEATURES]), 1e-6)
    spark.createDataFrame(scored).write.mode("overwrite").saveAsTable(scored_table)

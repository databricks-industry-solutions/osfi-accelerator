"""Train + MLflow-3 UC-register the credit-default PD classifier."""
import pandas as pd
from xgboost import XGBClassifier

from credit_pd.features import FEATURE_COLUMNS

_DEFAULT_PARAMS = {"n_estimators": 200, "max_depth": 6, "learning_rate": 0.1}


def train_classifier(X: pd.DataFrame, y: pd.Series, params: dict | None = None) -> XGBClassifier:
    model = XGBClassifier(**(params or _DEFAULT_PARAMS), eval_metric="logloss")
    model.fit(X[FEATURE_COLUMNS], y)
    return model


def log_and_register(
    model,
    X_sample,
    y_sample,
    uc_model_name: str,
    dataset,
) -> str:
    """Log the model with signature + input example + data lineage; register to UC; alias @champion.

    Args:
        model: Trained XGBClassifier.
        X_sample: Sample features (pandas DataFrame) for signature + input example.
        y_sample: Sample labels (pandas Series) for AUC metric.
        uc_model_name: UC three-part model name (catalog.schema.model).
        dataset: mlflow Dataset object (e.g. from mlflow.data.from_spark) — required.
                 Build it in the notebook where `spark` is available and pass it here.
                 Logged as a run input for lineage tracking.
    Returns:
        Registered model version string.
    """
    import mlflow
    from mlflow.models import infer_signature
    from mlflow.tracking import MlflowClient
    from sklearn.metrics import roc_auc_score

    mlflow.set_registry_uri("databricks-uc")

    with mlflow.start_run():
        # data lineage: guaranteed — dataset is required
        mlflow.log_input(dataset, context="training")

        mlflow.set_tags({"mrm_use_case": "credit_pd", "mrm_model_type": "classifier"})

        preds = model.predict(X_sample[FEATURE_COLUMNS])
        signature = infer_signature(X_sample[FEATURE_COLUMNS], preds)
        mlflow.log_metric(
            "train_auc",
            roc_auc_score(y_sample, model.predict_proba(X_sample[FEATURE_COLUMNS])[:, 1]),
        )

        info = mlflow.xgboost.log_model(
            xgb_model=model,
            name="pd_classifier",  # MLflow 3: use name, not artifact_path
            signature=signature,
            input_example=X_sample[FEATURE_COLUMNS].head(5),
            registered_model_name=uc_model_name,
        )

    client = MlflowClient(registry_uri="databricks-uc")
    version = info.registered_model_version
    client.set_registered_model_alias(uc_model_name, "champion", version)
    for key, value in {
        "mrm_use_case": "credit_pd",
        "mrm_model_type": "classifier",
        "mrm_risk_tier": "tier_1",
        "mrm_monitored_tables": f"{uc_model_name.rsplit('.', 1)[0]}.pd_scored",
    }.items():
        client.set_registered_model_tag(uc_model_name, key, value)
    return version

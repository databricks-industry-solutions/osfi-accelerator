"""Train + MLflow-3 UC-register the credit-default PD classifier."""
import pandas as pd
from xgboost import XGBClassifier

from credit_pd.features import FEATURE_COLUMNS

_DEFAULT_PARAMS = {"n_estimators": 200, "max_depth": 6, "learning_rate": 0.1}


def train_classifier(X: pd.DataFrame, y: pd.Series, params: dict | None = None) -> XGBClassifier:
    model = XGBClassifier(**(params or _DEFAULT_PARAMS), eval_metric="logloss")
    model.fit(X[FEATURE_COLUMNS], y)
    return model


GOVERNED_TAGS = {
    "mrm_use_case": "credit_pd",
    "mrm_model_type": "classifier",
    "mrm_risk_tier": "tier_1",
    "mrm_materiality": "HIGH",
    "mrm_complexity": "MEDIUM",
    "mrm_review_status": "REQUESTED",
}


def log_and_register(
    model,
    X_sample,
    y_sample,
    uc_model_name: str,
    dataset,
    metrics: dict | None = None,
    params: dict | None = None,
    promote: bool = True,
) -> str:
    """Log the model with signature, input example, lineage, metrics and documentation; register
    it to UC; optionally alias it @champion; set descriptions and governed tags.

    Args:
        model: Trained XGBClassifier.
        X_sample: Sample features (pandas DataFrame) for signature + input example.
        y_sample: Sample labels (pandas Series); used for train AUC when *metrics* is None.
        uc_model_name: UC three-part model name (catalog.schema.model).
        dataset: mlflow Dataset object (e.g. from mlflow.data.from_spark) — required.
                 Build it in the notebook where `spark` is available and pass it here.
                 Logged as a run input for lineage tracking.
        metrics: Holdout evaluation (``credit_pd.evaluation.evaluate``). When given, every metric
                 is logged and the run and version descriptions are written from it.
        params: Training parameters to log (default: the classifier's defaults).
        promote: Move the champion alias for the legacy showcase. The governed lifecycle
                 passes False and moves the alias only after independent approval.
    Returns:
        Registered model version string.
    """
    import mlflow
    from mlflow.models import infer_signature
    from mlflow.tracking import MlflowClient
    from sklearn.metrics import roc_auc_score

    from credit_pd import documentation

    mlflow.set_registry_uri("databricks-uc")
    params = dict(params or _DEFAULT_PARAMS)

    with mlflow.start_run():
        # data lineage: guaranteed — dataset is required
        mlflow.log_input(dataset, context="training")

        mlflow.set_tags({"mrm_use_case": "credit_pd", "mrm_model_type": "classifier"})
        mlflow.log_params(params)

        preds = model.predict(X_sample[FEATURE_COLUMNS])
        signature = infer_signature(X_sample[FEATURE_COLUMNS], preds)
        if metrics:
            mlflow.log_metrics(metrics)
            mlflow.log_dict(metrics, "evaluation/metrics.json")
            # The run description the evidence pack and the pre-validation agent read.
            mlflow.set_tag("mlflow.note.content", documentation.run_description(params, metrics))
        else:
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
    if promote:
        client.set_registered_model_alias(uc_model_name, "champion", version)
    client.update_registered_model(uc_model_name, description=documentation.MODEL_DESCRIPTION)
    if metrics:
        client.update_model_version(uc_model_name, version,
                                    description=documentation.version_description(metrics))
    for key, value in {
        "mrm_use_case": GOVERNED_TAGS["mrm_use_case"],
        "mrm_model_type": GOVERNED_TAGS["mrm_model_type"],
        "mrm_risk_tier": GOVERNED_TAGS["mrm_risk_tier"],
        "mrm_materiality": GOVERNED_TAGS["mrm_materiality"],
        "mrm_complexity": GOVERNED_TAGS["mrm_complexity"],
        "mrm_review_status": GOVERNED_TAGS["mrm_review_status"],
        "mrm_monitored_tables": f"{uc_model_name.rsplit('.', 1)[0]}.pd_scored",
    }.items():
        client.set_registered_model_tag(uc_model_name, key, value)
    return version

"""Run the aggregate-loss simulation, log+register it, write per-scenario outputs.

Model-of-models lineage is asserted two ways:
1. Tag ``mrm_upstream_models`` + param ``upstream_severity_model_uri`` on the MLflow run.
2. ``mlflow.log_input`` with a Spark-backed dataset pointing to ``severity_predictions``
   (context="upstream_model_output"), creating a dataset-lineage edge in the UI.

The pyfunc is registered to UC as a simulation model (``mrm_model_type=simulation`` tag).
``@champion`` alias is set on the registered version.

Per-scenario outputs are written to ``simulation_scenario_outputs`` for label-less
monitoring (columns: scenario_id, portfolio_loss, simulation_run_id,
simulation_run_date, config_fingerprint, var_99, var_99_5, tvar_99).
"""
import os
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from capital_sim.simulation import compute_risk_metrics, simulate_portfolio_losses

CONFIG_FINGERPRINT = "v1.0.0-2026-09-12"


def run_and_register(
    spark,
    scored_pdf: pd.DataFrame,
    sim_model_path: str,
    uc_model_name: str,
    upstream_model_uri: str,
    scored_table: str,
    outputs_table: str,
    experiment: str,
    n_scenarios: int = 20_000,
) -> str:
    """Run the simulation, log+register the pyfunc, write the outputs table.

    Args:
        spark: Active SparkSession (notebook-provided).
        scored_pdf: Pandas DataFrame from ``severity_predictions`` with columns
            ``expected_claim_count`` and ``predicted_severity``.
        sim_model_path: Absolute path to ``sim_model.py`` (logged via Models-from-Code).
        uc_model_name: UC three-part name, e.g. ``catalog.schema.capital_sim``.
        upstream_model_uri: URI of the upstream severity model, e.g.
            ``models:/catalog.schema.claim_severity@champion``.
        scored_table: Fully-qualified name of ``severity_predictions`` Delta table
            (used for dataset-lineage edge).
        outputs_table: Fully-qualified name of ``simulation_scenario_outputs`` table.
        experiment: MLflow experiment path, e.g. ``"<workspace_dir>/experiments/capital_sim"``.
        n_scenarios: Number of Monte-Carlo scenarios (default 20_000).

    Returns:
        MLflow run_id of the logged simulation run.
    """
    import mlflow
    from mlflow.models import infer_signature
    from mlflow.tracking import MlflowClient

    mlflow.set_registry_uri("databricks-uc")
    mlflow.set_experiment(experiment)

    lambdas = scored_pdf["expected_claim_count"].to_numpy()
    log_means = np.log(np.maximum(scored_pdf["predicted_severity"].to_numpy(), 1e-6))
    losses = simulate_portfolio_losses(lambdas, log_means, n_scenarios=n_scenarios)
    metrics = compute_risk_metrics(losses)

    example = scored_pdf[["expected_claim_count", "predicted_severity"]].head(3)
    sig = infer_signature(example, pd.DataFrame([metrics]))

    with mlflow.start_run(run_name="aggregate_loss_sim") as run:
        run_id = run.info.run_id

        # params — config + asserted model-of-models lineage
        mlflow.log_params({
            "n_scenarios": n_scenarios,
            "mrm_config_fingerprint": CONFIG_FINGERPRINT,
            "upstream_severity_model_uri": upstream_model_uri,
        })
        mlflow.log_metrics(metrics)

        # asserted lineage tag (tag-level edge, visible in run UI)
        mlflow.set_tag("mrm_upstream_models", upstream_model_uri)

        # asserted lineage via dataset edge to the upstream scored output table
        mlflow.log_input(
            mlflow.data.from_spark(spark.table(scored_table), table_name=scored_table),
            context="upstream_model_output",
        )

        # loss distribution artifact for downstream monitoring / inspection
        np.save("/tmp/loss_distribution.npy", losses)
        mlflow.log_artifact("/tmp/loss_distribution.npy", artifact_path="outputs")

        # log + register the pyfunc via Models-from-Code
        # model_type= is version-fragile and redundant with the registered-model tag below;
        # drop it here and rely on the tag as the authoritative signal.
        #
        # code_paths must be the package *directory* (not just simulation.py) so that
        # capital_sim is importable at load time.  At log-time validation MLflow
        # executes sim_model.py before adding code_paths to sys.path; the package-dir
        # approach works because the installed package satisfies the import then.
        info = mlflow.pyfunc.log_model(
            name="simulation",
            python_model=sim_model_path,
            code_paths=[os.path.dirname(sim_model_path)],
            signature=sig,
            input_example=example,
            registered_model_name=uc_model_name,
        )

    # promote @champion + set registered-model tags
    client = MlflowClient(registry_uri="databricks-uc")
    client.set_registered_model_alias(uc_model_name, "champion", info.registered_model_version)
    for key, value in {
        "mrm_use_case": "capital_sim",
        "mrm_model_type": "simulation",
        "mrm_risk_tier": "tier_1",
        "mrm_monitored_tables": outputs_table,
        "mrm_config_fingerprint": CONFIG_FINGERPRINT,
        "mrm_upstream_models": upstream_model_uri,
    }.items():
        client.set_registered_model_tag(uc_model_name, key, value)

    # per-scenario outputs table for label-less monitoring
    out = pd.DataFrame({
        "scenario_id": np.arange(len(losses)),
        "portfolio_loss": losses,
    })
    out["simulation_run_id"] = run_id
    out["simulation_run_date"] = datetime.now(tz=UTC)
    out["config_fingerprint"] = CONFIG_FINGERPRINT
    for k in ("var_99", "var_99_5", "tvar_99"):
        out[k] = metrics[k]

    spark.createDataFrame(out).write.mode("append").saveAsTable(outputs_table)
    return run_id

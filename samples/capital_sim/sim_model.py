"""Pyfunc wrapper for the aggregate-loss simulation (logged via Models-from-Code).

This file is logged verbatim via ``python_model="<pkg>/sim_model.py"`` (Models-from-Code
pattern: no class pickling, no version-drift across runtimes).

Import note: ``register.py`` passes ``code_paths=[pkg_dir]`` (the whole capital_sim
package directory), so ``capital_sim`` is importable from the bundled code at load
time.  Use the package-qualified import ``from capital_sim.simulation import ...``
because at MLflow log-time validation the package is already installed and the
flat ``simulation`` alias is NOT on sys.path (code_paths are added after validation).
"""
import mlflow
import numpy as np
import pandas as pd
from mlflow.pyfunc import PythonModel

# Package-qualified import: register.py ships code_paths=[pkg_dir], so capital_sim
# is available both at log-time (installed package) and at load-time (bundled code).
from capital_sim.simulation import compute_risk_metrics, simulate_portfolio_losses


class CapitalSimulationModel(PythonModel):
    """Aggregate-loss Monte-Carlo pyfunc.

    Input DataFrame columns
    -----------------------
    expected_claim_count : float
        Poisson lambda for each policy.
    predicted_severity : float
        Geometric-mean severity prediction (raw, not log-transformed).

    Optional params
    ---------------
    n_scenarios : int  (default 20_000)
        Number of Monte-Carlo scenarios.

    Returns
    -------
    Single-row DataFrame with keys from ``compute_risk_metrics``:
    mean_loss, std_loss, var_99, var_99_5, tvar_99, ec_99, ec_99_5.
    """

    def predict(self, context, model_input: pd.DataFrame, params=None) -> pd.DataFrame:
        params = params or {}
        n_scenarios = int(params.get("n_scenarios", 20_000))
        lambdas = model_input["expected_claim_count"].to_numpy()
        log_means = np.log(np.maximum(model_input["predicted_severity"].to_numpy(), 1e-6))
        losses = simulate_portfolio_losses(lambdas, log_means, n_scenarios=n_scenarios)
        return pd.DataFrame([compute_risk_metrics(losses)])


mlflow.models.set_model(CapitalSimulationModel())

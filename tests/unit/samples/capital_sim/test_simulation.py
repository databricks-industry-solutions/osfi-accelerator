import numpy as np
import pytest
from capital_sim.simulation import compute_risk_metrics, simulate_portfolio_losses


def _losses():
    lambdas = np.array([1.2, 0.8, 1.5, 0.5])
    log_means = np.log(np.array([2000.0, 5000.0, 1500.0, 8000.0]))
    return simulate_portfolio_losses(lambdas, log_means, n_scenarios=20000, seed=42)

def test_reproducible_under_seed():
    a = _losses(); b = _losses()
    assert np.array_equal(a, b)             # same config+seed => identical

def test_risk_metric_ordering():
    m = compute_risk_metrics(_losses())
    assert m["mean_loss"] < m["var_99"] < m["var_99_5"] <= m["tvar_99"]
    assert m["ec_99"] == m["var_99"] - m["mean_loss"]
    assert m["ec_99_5"] == m["var_99_5"] - m["mean_loss"]

def test_higher_lambda_higher_mean_loss():
    lm = np.log(np.array([3000.0]))
    lo = compute_risk_metrics(simulate_portfolio_losses(np.array([0.3]), lm, n_scenarios=20000, seed=1))
    hi = compute_risk_metrics(simulate_portfolio_losses(np.array([3.0]), lm, n_scenarios=20000, seed=1))
    assert hi["mean_loss"] > lo["mean_loss"]

def test_metric_keys():
    assert set(compute_risk_metrics(_losses())) == {
        "mean_loss", "std_loss", "var_99", "var_99_5", "tvar_99", "ec_99", "ec_99_5",
    }

def test_mismatched_input_lengths_raise():
    # A length mismatch must fail loudly instead of zip() silently dropping policies.
    with pytest.raises(ValueError, match="same length"):
        simulate_portfolio_losses(
            np.array([1.2, 0.8, 1.5]), np.log(np.array([2000.0, 5000.0])), n_scenarios=100
        )

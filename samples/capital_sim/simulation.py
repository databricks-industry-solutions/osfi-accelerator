"""Pure frequency-severity Monte-Carlo aggregate-loss simulation core (seeded)."""
import numpy as np


def simulate_portfolio_losses(policy_lambdas, severity_log_means, severity_log_std=0.8,
                              n_scenarios=20000, seed=42):
    """Vectorised per-policy loop (memory-safe: never allocates (n_scenarios, n_policies)).

    For each policy: draw counts ~ Poisson(lambda) over all scenarios, then severities
    ~ Lognormal(log_mean, log_std); sum active claims into the portfolio loss.
    """
    lambdas = np.asarray(policy_lambdas)
    log_means = np.asarray(severity_log_means)
    if lambdas.shape[0] != log_means.shape[0]:
        raise ValueError(
            "policy_lambdas and severity_log_means must have the same length; "
            f"got {lambdas.shape[0]} and {log_means.shape[0]}"
        )
    rng = np.random.default_rng(seed)
    losses = np.zeros(n_scenarios)
    for lam, log_mu in zip(lambdas, log_means):
        counts = rng.poisson(lam, size=n_scenarios)
        max_c = int(counts.max())
        if max_c == 0:
            continue
        sev = rng.lognormal(log_mu, severity_log_std, size=(n_scenarios, max_c))
        active = np.arange(max_c)[None, :] < counts[:, None]
        losses += (sev * active).sum(axis=1)
    return losses


def compute_risk_metrics(losses) -> dict:
    """Empirical VaR/TVaR + economic-capital add-ons from the simulated loss vector."""
    losses = np.asarray(losses)

    mean_loss = float(losses.mean())

    # Compute the 0.99 threshold once; reuse for both var_99 and the tvar_99 tail.
    thr_99 = np.quantile(losses, 0.99, method="higher")
    var_99 = float(thr_99)
    var_99_5 = float(np.quantile(losses, 0.995, method="higher"))

    # Textbook CVaR: E[L | L >= VaR] (inclusive boundary).
    tail_99 = losses[losses >= thr_99]
    tvar_99 = float(tail_99.mean()) if tail_99.size else float(thr_99)

    return {
        "mean_loss": mean_loss,
        "std_loss": float(losses.std()),
        "var_99": var_99,
        "var_99_5": var_99_5,
        "tvar_99": tvar_99,
        "ec_99": var_99 - mean_loss,
        "ec_99_5": var_99_5 - mean_loss,
    }

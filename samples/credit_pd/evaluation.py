"""Holdout evaluation for the credit PD classifier: the performance-testing evidence.

All functions are pure (pandas / numpy / scikit-learn) so they are unit-tested off-cluster.

* ``holdout_split`` — a deterministic, stratified train / holdout split.
* ``ks_statistic`` — Kolmogorov-Smirnov separation between defaulters and non-defaulters.
* ``psi`` — population stability index between two score distributions.
* ``disparity_ratio`` — ratio of predicted default rates between two groups (illustrative).
* ``evaluate`` — every metric the training run logs, as a flat dict.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from credit_pd.features import FEATURE_COLUMNS

GROUP_COLUMN = "applicant_group"  # synthetic, illustrative only; never a model feature


def holdout_split(X: pd.DataFrame, y: pd.Series, holdout_frac: float = 0.2,
                  seed: int = 42) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
    """Stratified split on the label (same default rate in train and holdout)."""
    from sklearn.model_selection import train_test_split

    X_tr, X_ho, y_tr, y_ho = train_test_split(X, y, test_size=holdout_frac, random_state=seed,
                                              stratify=y if y.nunique() > 1 else None)
    return X_tr, X_ho, y_tr, y_ho


def ks_statistic(y: pd.Series, scores: np.ndarray) -> float:
    """Max distance between the score CDFs of defaulters (1) and non-defaulters (0)."""
    y = np.asarray(y)
    scores = np.asarray(scores, dtype=float)
    pos, neg = np.sort(scores[y == 1]), np.sort(scores[y == 0])
    if not len(pos) or not len(neg):
        return 0.0
    grid = np.unique(scores)
    cdf_pos = np.searchsorted(pos, grid, side="right") / len(pos)
    cdf_neg = np.searchsorted(neg, grid, side="right") / len(neg)
    return float(np.max(np.abs(cdf_pos - cdf_neg)))


def psi(expected: np.ndarray, actual: np.ndarray, bins: int = 10) -> float:
    """Population stability index of *actual* against *expected* (quantile bins of expected).

    Rule of thumb: < 0.1 stable, 0.1-0.25 moderate shift, > 0.25 significant shift.
    """
    expected = np.asarray(expected, dtype=float)
    actual = np.asarray(actual, dtype=float)
    edges = np.unique(np.quantile(expected, np.linspace(0, 1, bins + 1)))
    if len(edges) < 2:
        return 0.0
    edges[0], edges[-1] = -np.inf, np.inf
    e = np.histogram(expected, edges)[0] / len(expected)
    a = np.histogram(actual, edges)[0] / len(actual)
    e, a = np.clip(e, 1e-6, None), np.clip(a, 1e-6, None)
    return float(np.sum((a - e) * np.log(a / e)))


def disparity_ratio(predicted_default: np.ndarray, group: pd.Series) -> float | None:
    """Lowest / highest predicted default rate across groups (1.0 = parity), or None."""
    rates = pd.Series(np.asarray(predicted_default, dtype=float), index=group.index) \
        .groupby(group).mean()
    if len(rates) < 2 or rates.max() == 0:
        return None
    return float(rates.min() / rates.max())


def evaluate(model, X_tr: pd.DataFrame, y_tr: pd.Series, X_ho: pd.DataFrame,
             y_ho: pd.Series) -> dict[str, float]:
    """Train and holdout discrimination, calibration, stability and (illustrative) disparity."""
    from sklearn.metrics import brier_score_loss, roc_auc_score

    p_tr = model.predict_proba(X_tr[FEATURE_COLUMNS])[:, 1]
    p_ho = model.predict_proba(X_ho[FEATURE_COLUMNS])[:, 1]
    metrics = {
        "train_auc": float(roc_auc_score(y_tr, p_tr)),
        "holdout_auc": float(roc_auc_score(y_ho, p_ho)),
        "holdout_ks": ks_statistic(y_ho, p_ho),
        "holdout_brier": float(brier_score_loss(y_ho, p_ho)),
        "holdout_default_rate": float(np.mean(y_ho)),
        "holdout_mean_pd": float(np.mean(p_ho)),
        "psi_train_vs_holdout": psi(p_tr, p_ho),
    }
    if GROUP_COLUMN in X_ho:
        ratio = disparity_ratio(p_ho, X_ho[GROUP_COLUMN])
        if ratio is not None:
            metrics["illustrative_disparity_ratio"] = ratio
    return metrics

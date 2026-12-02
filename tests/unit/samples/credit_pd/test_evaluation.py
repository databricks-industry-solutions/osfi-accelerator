import numpy as np
import pandas as pd
import pytest
from credit_pd import documentation
from credit_pd.evaluation import (
    GROUP_COLUMN,
    disparity_ratio,
    evaluate,
    holdout_split,
    ks_statistic,
    psi,
)
from credit_pd.features import FEATURE_COLUMNS
from credit_pd.train import train_classifier


def _data(n=400, seed=0):
    rng = np.random.default_rng(seed)
    X = pd.DataFrame(rng.normal(size=(n, len(FEATURE_COLUMNS))), columns=FEATURE_COLUMNS)
    y = pd.Series((X["credit_score"] + rng.normal(scale=0.5, size=n) < 0).astype(int))
    X[GROUP_COLUMN] = np.where(rng.random(n) < 0.5, "A", "B")
    return X, y


def test_holdout_split_is_stratified_and_deterministic():
    X, y = _data()
    a = holdout_split(X, y)
    b = holdout_split(X, y)
    assert len(a[1]) == 80 and a[1].index.equals(b[1].index)
    assert abs(a[2].mean() - a[3].mean()) < 0.02


def test_ks_is_one_for_perfect_separation_and_zero_without_a_class():
    y = pd.Series([0, 0, 1, 1])
    assert ks_statistic(y, np.array([0.1, 0.2, 0.8, 0.9])) == pytest.approx(1.0)
    assert ks_statistic(pd.Series([1, 1]), np.array([0.1, 0.2])) == 0.0


def test_psi_is_near_zero_for_same_distribution_and_large_for_shift():
    rng = np.random.default_rng(1)
    base = rng.normal(size=5000)
    assert psi(base, rng.normal(size=5000)) < 0.02
    assert psi(base, rng.normal(loc=1.5, size=5000)) > 0.25
    assert psi(np.ones(10), np.ones(10)) == 0.0


def test_disparity_ratio():
    g = pd.Series(["A", "A", "B", "B"])
    assert disparity_ratio(np.array([1, 1, 1, 0]), g) == pytest.approx(0.5)
    assert disparity_ratio(np.array([0, 0, 0, 0]), g) is None
    assert disparity_ratio(np.array([1, 0]), pd.Series(["A", "A"])) is None


def test_evaluate_and_documentation_quote_every_metric():
    X, y = _data()
    X_tr, X_ho, y_tr, y_ho = holdout_split(X, y)
    model = train_classifier(X_tr, y_tr, params={"n_estimators": 20, "max_depth": 3})
    m = evaluate(model, X_tr, y_tr, X_ho, y_ho)
    assert {"train_auc", "holdout_auc", "holdout_ks", "holdout_brier", "holdout_default_rate",
            "holdout_mean_pd", "psi_train_vs_holdout",
            "illustrative_disparity_ratio"} <= set(m)
    assert 0.5 < m["holdout_auc"] <= 1.0
    run = documentation.run_description({"n_estimators": 20}, m)
    version = documentation.version_description(m)
    assert f"{m['holdout_auc']:.3f}" in run and f"{m['holdout_auc']:.3f}" in version
    assert "illustrative" in run
    no_group = {k: v for k, v in m.items() if k != "illustrative_disparity_ratio"}
    assert "No disparity check" in documentation.run_description({}, no_group)
    assert "HIGH" in documentation.MODEL_DESCRIPTION and "synthetic" in documentation.MODEL_DESCRIPTION


def test_train_ignores_the_group_column():
    X, y = _data()
    model = train_classifier(X, y, params={"n_estimators": 10, "max_depth": 2})
    assert len(model.feature_importances_) == len(FEATURE_COLUMNS)

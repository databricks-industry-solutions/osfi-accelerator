import numpy as np
import pandas as pd
from credit_pd.features import FEATURE_COLUMNS
from credit_pd.train import train_classifier


def test_train_classifier_fits_and_predicts():
    rng = np.random.default_rng(0)
    X = pd.DataFrame(rng.normal(size=(200, len(FEATURE_COLUMNS))), columns=FEATURE_COLUMNS)
    # separable-ish label from one feature
    y = pd.Series((X["credit_score"] < 0).astype(int))
    model = train_classifier(X, y, params={"n_estimators": 20, "max_depth": 3})
    preds = model.predict(X)
    assert set(np.unique(preds)).issubset({0, 1})
    assert len(model.feature_importances_) == 6


def test_governed_tags_match_the_documented_ratings():
    from credit_pd.train import GOVERNED_TAGS

    assert GOVERNED_TAGS["mrm_materiality"] == "HIGH"
    assert GOVERNED_TAGS["mrm_complexity"] == "MEDIUM"
    assert GOVERNED_TAGS["mrm_review_status"] == "REQUESTED"
    assert GOVERNED_TAGS["mrm_risk_tier"] == "tier_1"

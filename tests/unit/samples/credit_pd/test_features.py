import pandas as pd
from credit_pd.features import FEATURE_COLUMNS, LABEL_COLUMN, add_derived_features


def test_add_derived_features_values():
    df = pd.DataFrame({
        "loan_amount": [120000.0],
        "term_years": [10],
        "interest_rate": [0.05],
        "credit_score": [700],
        "annual_income": [60000.0],
    })
    out = add_derived_features(df)
    # monthly_payment = 120000 / (10*12) = 1000.0
    assert out["monthly_payment"].iloc[0] == 1000.0
    # loan_to_income = 120000 / 60000 = 2.0
    assert out["loan_to_income"].iloc[0] == 2.0

def test_feature_and_label_columns():
    assert LABEL_COLUMN == "default_label"
    assert FEATURE_COLUMNS == [
        "loan_amount", "term_years", "interest_rate",
        "credit_score", "monthly_payment", "loan_to_income",
    ]

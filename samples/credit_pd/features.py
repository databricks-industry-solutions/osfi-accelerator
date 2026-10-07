"""Feature engineering for the credit-default PD classifier."""
import pandas as pd

LABEL_COLUMN = "default_label"
FEATURE_COLUMNS = [
    "loan_amount", "term_years", "interest_rate",
    "credit_score", "monthly_payment", "loan_to_income",
]


def add_derived_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["monthly_payment"] = out["loan_amount"] / (out["term_years"] * 12)
    out["loan_to_income"] = out["loan_amount"] / out["annual_income"]
    return out

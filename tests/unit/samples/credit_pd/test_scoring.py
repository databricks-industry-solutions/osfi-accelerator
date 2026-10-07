from datetime import UTC, datetime

import pandas as pd
from credit_pd.features import FEATURE_COLUMNS, LABEL_COLUMN
from credit_pd.scoring import score_frame


class _Model:
    def predict(self, X):
        return [1 if v > 600 else 0 for v in X["credit_score"]]


def test_score_frame_columns_and_types():
    row = {c: 1.0 for c in FEATURE_COLUMNS}
    pdf = pd.DataFrame([{**row, "credit_score": 700.0, LABEL_COLUMN: 1},
                        {**row, "credit_score": 500.0, LABEL_COLUMN: 0}])
    ts = datetime(2026, 1, 1, tzinfo=UTC)
    out = score_frame(_Model(), pdf, "3", ts)
    assert list(out.columns) == [*FEATURE_COLUMNS, LABEL_COLUMN, "prediction", "model_version",
                                 "scored_at"]
    assert out["prediction"].tolist() == [1.0, 0.0]
    assert out[LABEL_COLUMN].dtype == float
    assert set(out["model_version"]) == {"3"}

"""Batch-score the portfolio with the champion model (feeds the label-aware monitor)."""

from __future__ import annotations

import pandas as pd

from credit_pd.features import FEATURE_COLUMNS, LABEL_COLUMN


def score_frame(model, pdf: pd.DataFrame, version: str, scored_at) -> pd.DataFrame:
    out = pdf[[*FEATURE_COLUMNS, LABEL_COLUMN]].copy()
    out[LABEL_COLUMN] = out[LABEL_COLUMN].astype(float)
    out["prediction"] = pd.Series(model.predict(pdf[FEATURE_COLUMNS]), index=pdf.index).astype(float)
    out["model_version"] = str(version)
    out["scored_at"] = scored_at
    return out

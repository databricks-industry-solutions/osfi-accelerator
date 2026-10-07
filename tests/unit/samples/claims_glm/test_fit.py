import numpy as np
import pandas as pd
from claims_glm.fit import FORMULA, fit_frequency_glm


def _make_frame(n=4000, seed=0):
    rng = np.random.default_rng(seed)
    age = rng.choice(["26-45", "18-25"], size=n, p=[0.7, 0.3])
    region = rng.choice(["QC", "ON"], size=n)
    vehicle = rng.choice(["sedan", "luxury"], size=n)
    exposure = rng.uniform(0.1, 1.0, size=n)
    # 18-25 is ~2x riskier than 26-45
    base = np.where(age == "18-25", 0.20, 0.10)
    mu = base * exposure
    claim_count = rng.poisson(mu)
    return pd.DataFrame({
        "age_band": age, "region": region, "vehicle_class": vehicle,
        "exposure_years": exposure, "claim_count": claim_count,
    })

def test_formula_is_frequency_spec():
    assert FORMULA == "claim_count ~ C(age_band) + C(region) + C(vehicle_class)"

def test_fit_recovers_age_signal_and_uses_poisson_log():
    res = fit_frequency_glm(_make_frame())
    assert res.family.__class__.__name__ == "Poisson"
    assert res.family.link.__class__.__name__ == "Log"
    # statsmodels C() uses the first SORTED level ("18-25") as the reference, so the
    # recovered dummy is C(age_band)[T.26-45]; 26-45 is ~half the risk of the 18-25
    # baseline, so its coefficient must be NEGATIVE (there is no [T.18-25] term).
    age_terms = [p for p in res.params.index if "age_band" in p and "26-45" in p]
    assert len(age_terms) == 1
    assert res.params[age_terms[0]] < -0.3   # ~log(0.10/0.20)=-0.69 expected; loose bound

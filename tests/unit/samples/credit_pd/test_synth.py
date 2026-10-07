from credit_pd.synth import default_probability


def test_default_probability_monotonic_and_bounded():
    p_low = default_probability(500)
    p_high = default_probability(800)
    assert 0.0 < p_high < p_low < 1.0          # lower score => higher default prob
    assert abs(default_probability(600) - 0.5) < 1e-9  # calibrated midpoint at 600

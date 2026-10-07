from claims_glm.rating import (
    AGE_REL,
    BASE_FREQ,
    REGION_REL,
    VEHICLE_REL,
    expected_frequency,
    portfolio_loss_ratio,
)


def test_expected_frequency_is_product_of_relativities():
    # 0.08 * 2.1(18-25) * 1.15(ON) * 1.35(luxury) * 0.5 exposure
    expected = BASE_FREQ * AGE_REL["18-25"] * REGION_REL["ON"] * VEHICLE_REL["luxury"] * 0.5
    assert expected_frequency("18-25", "ON", "luxury", 0.5) == expected

def test_expected_frequency_scales_with_exposure():
    a = expected_frequency("26-45", "QC", "sedan", 1.0)
    b = expected_frequency("26-45", "QC", "sedan", 0.5)
    assert a == 2.0 * b

def test_portfolio_loss_ratio():
    assert portfolio_loss_ratio(250.0, 1000.0) == 0.25

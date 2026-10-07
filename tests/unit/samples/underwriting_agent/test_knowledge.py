from underwriting_agent.knowledge import (
    PRODUCT_THRESHOLDS,
    eligibility_rules,
    format_policy_section,
    is_advisory,
    policy_rows,
)


def test_conventional_thresholds_present():
    t = PRODUCT_THRESHOLDS["conventional"]
    assert t["min_fico"] == 640
    assert t["max_dti"] == 0.43
    assert t["max_ltv"] == 0.97

def test_fico_below_min_is_ineligible():
    r = eligibility_rules("conventional", fico=620, dti=0.30, ltv=0.80)
    assert r["eligible"] is False
    fico_crit = next(c for c in r["criteria"] if c["name"] == "fico")
    assert fico_crit["pass"] is False
    assert fico_crit["required"] == 640
    assert fico_crit["actual"] == 620

def test_fico_at_threshold_passes():
    r = eligibility_rules("conventional", fico=640, dti=0.30, ltv=0.80)
    fico_crit = next(c for c in r["criteria"] if c["name"] == "fico")
    assert fico_crit["pass"] is True

def test_all_criteria_pass_is_eligible():
    r = eligibility_rules("conventional", fico=720, dti=0.30, ltv=0.80)
    assert r["eligible"] is True
    assert all(c["pass"] for c in r["criteria"])

def test_dti_above_max_fails():
    r = eligibility_rules("conventional", fico=720, dti=0.50, ltv=0.80)
    assert r["eligible"] is False
    dti_crit = next(c for c in r["criteria"] if c["name"] == "dti")
    assert dti_crit["pass"] is False

def test_format_policy_section_known_and_unknown():
    assert "640" in format_policy_section("min_fico")
    assert format_policy_section("does_not_exist") == ""

def test_is_advisory_flags_binding_language():
    assert is_advisory("Based on policy 3.1, this scenario appears to meet the FICO minimum.") is True
    assert is_advisory("You are approved for the loan.") is False

def test_policy_rows_shape():
    rows = policy_rows()
    assert len(rows) >= 4
    row = rows[0]
    assert set(row.keys()) == {"topic", "product", "section_text"}

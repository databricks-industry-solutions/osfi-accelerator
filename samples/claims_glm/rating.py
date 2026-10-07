"""Rating relativities + expected claim frequency (the signal the GLM recovers)."""

BASE_FREQ = 0.08
AGE_REL = {"18-25": 2.1, "26-45": 1.0, "46-65": 0.75, "65+": 0.90}
REGION_REL = {"ON": 1.15, "QC": 0.95, "AB": 1.05, "BC": 1.20, "OTHER": 0.85}
VEHICLE_REL = {"sedan": 1.0, "suv": 1.1, "pickup": 0.85, "luxury": 1.35}


def expected_frequency(age_band: str, region: str, vehicle_class: str,
                       exposure_years: float) -> float:
    return (
        BASE_FREQ
        * AGE_REL[age_band]
        * REGION_REL[region]
        * VEHICLE_REL[vehicle_class]
        * exposure_years
    )


def portfolio_loss_ratio(total_claims: float, earned_premium: float) -> float:
    return total_claims / earned_premium

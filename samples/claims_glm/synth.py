"""Synthetic insurance book for the claims-frequency GLM.

Claim counts are drawn from Poisson(expected_frequency(...)) using the SAME
relativities the GLM will recover — rating.py is the single source of truth.
"""
from pyspark.sql import functions as F


def generate(spark, catalog: str, schema: str, n_policies: int = 100_000):
    from claims_glm.rating import AGE_REL, BASE_FREQ, REGION_REL, VEHICLE_REL

    age_levels = list(AGE_REL.keys())
    region_levels = list(REGION_REL.keys())
    vehicle_levels = list(VEHICLE_REL.keys())

    @F.pandas_udf("int")
    def draw_claims(age, region, vehicle, exposure):
        import numpy as np
        import pandas as pd
        mu = (
            BASE_FREQ
            * age.map(AGE_REL)
            * region.map(REGION_REL)
            * vehicle.map(VEHICLE_REL)
            * exposure
        )
        return pd.Series(np.random.poisson(mu.to_numpy()).astype("int"))

    @F.pandas_udf("float")
    def draw_severity(claim_count):
        import numpy as np
        import pandas as pd
        n = claim_count.to_numpy()
        sev = np.where(n > 0, np.random.gamma(2.0, 2500.0, size=len(n)) * n, 0.0)
        return pd.Series(sev.astype("float32"))

    policies = spark.range(0, n_policies).select(
        F.concat(F.lit("POL-"), F.lpad(F.col("id").cast("string"), 7, "0")).alias("policy_id"),
        F.element_at(F.array(*[F.lit(x) for x in age_levels]),
                     (F.floor(F.rand() * len(age_levels)) + 1).cast("int")).alias("age_band"),
        F.element_at(F.array(*[F.lit(x) for x in region_levels]),
                     (F.floor(F.rand() * len(region_levels)) + 1).cast("int")).alias("region"),
        F.element_at(F.array(*[F.lit(x) for x in vehicle_levels]),
                     (F.floor(F.rand() * len(vehicle_levels)) + 1).cast("int")).alias("vehicle_class"),
        F.round(F.rand() * 0.92 + 0.08, 2).alias("exposure_years"),
        F.exp(F.lit(7.24) + F.randn() * 0.35).alias("annual_premium"),
    )
    experience = (
        policies
        .withColumn("claim_count", draw_claims("age_band", "region", "vehicle_class", "exposure_years"))
        .withColumn("total_claim_amount", draw_severity("claim_count"))
    )
    experience.write.mode("overwrite").saveAsTable(f"{catalog}.{schema}.claims_experience")

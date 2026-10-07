"""Synthetic insurance policy/claims book for the economic-capital simulation."""
from pyspark.sql import functions as F

_LOB = ["auto", "property", "liability", "marine"]
_LOB_SEV = {"auto": 3000.0, "property": 12000.0, "liability": 25000.0, "marine": 40000.0}


def generate(spark, catalog: str, schema: str, n_policies: int = 800):
    lob_col = F.element_at(
        F.array(*[F.lit(x) for x in _LOB]),
        (F.floor(F.rand() * len(_LOB)) + 1).cast("int"),
    )
    base_sev = F.create_map(*[item for k, v in _LOB_SEV.items() for item in (F.lit(k), F.lit(v))])
    df = (
        spark.range(0, n_policies)
        .select(
            F.concat(F.lit("POL-"), F.lpad(F.col("id").cast("string"), 6, "0")).alias("policy_id"),
            lob_col.alias("line_of_business"),
            F.round(F.exp(F.lit(11.5) + F.randn() * 0.5), 2).alias("avg_sum_insured"),
            F.round(F.rand() * 10 + 0.5, 1).alias("policy_age_years"),
            F.round(F.rand() * 1.8 + 0.2, 3).alias("expected_claim_count"),
        )
        # positive severity ~ base(LOB) scaled by sum insured, lognormal noise
        .withColumn(
            "claim_amount",
            F.round(
                base_sev[F.col("line_of_business")]
                * (F.col("avg_sum_insured") / 100000.0)
                * F.exp(F.randn() * 0.4),
                2,
            ),
        )
    )
    df.write.mode("overwrite").saveAsTable(f"{catalog}.{schema}.policies_features")

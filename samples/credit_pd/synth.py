"""Synthetic banking credit dataset for the PD classifier.

The pure `default_probability` helper defines the label's ground-truth relationship;
the Spark builders generate customers/loans/features into Unity Catalog.
"""
import math

_MIDPOINT = 600.0
_SCALE = 50.0


def default_probability(credit_score: float) -> float:
    """Logistic P(default): 0.5 at score 600, rising as score falls."""
    return 1.0 / (1.0 + math.exp((credit_score - _MIDPOINT) / _SCALE))


def generate(spark, catalog: str, schema: str, n_customers: int = 10_000, n_loans: int = 50_000):
    """Build customers -> loans -> features_engineered Delta tables in UC.

    Runs on Databricks (serverless Spark). Uses Faker inside pandas UDFs for parallelism;
    the default label is drawn from `default_probability(credit_score)`.

    The customers table carries a dense `cust_idx` column (0..n_customers-1) taken
    directly from the originating spark.range `id`.  Loans compute
    `_idx = abs(hash(loan_id)) % n_customers` (also 0..n_customers-1), so the
    inner join on `loans._idx == customers.cust_idx` is guaranteed to match.
    (Using monotonically_increasing_id() would produce sparse 64-bit values that
    never align with the dense hash modulo and would yield a near-empty join.)
    """
    from pyspark.sql import functions as F
    from pyspark.sql.types import StringType

    @F.pandas_udf(StringType())
    def fake_name(ids):
        import pandas as pd
        from faker import Faker
        fake = Faker()
        return pd.Series([fake.name() for _ in range(len(ids))])

    # Build customers with a dense integer key cust_idx = the range id (0..n_customers-1)
    customers = (
        spark.range(0, n_customers)
        .select(
            F.col("id").alias("cust_idx"),
            F.concat(F.lit("CUST-"), F.lpad(F.col("id").cast("string"), 6, "0")).alias("customer_id"),
            fake_name(F.col("id")).alias("customer_name"),
            (40000 + F.abs(F.randn()) * 30000).cast("double").alias("annual_income"),
            F.when(F.rand() < 0.95, (560 + F.abs(F.randn()) * 80))
             .otherwise(460 + F.abs(F.randn()) * 50).cast("int").alias("credit_score"),
        )
    )
    customers.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{catalog}.{schema}.customers")

    # Read persisted customers to guarantee the dense cust_idx is stable
    cust = spark.table(f"{catalog}.{schema}.customers")

    # Build loans; _idx is a dense key in 0..n_customers-1 matching cust_idx
    loans = (
        spark.range(0, n_loans)
        .select(
            F.concat(F.lit("LOAN-"), F.lpad(F.col("id").cast("string"), 8, "0")).alias("loan_id"),
            (F.abs(F.hash(F.col("id"))) % n_customers).alias("_idx"),
            (50000 + F.abs(F.randn()) * 100000).cast("double").alias("loan_amount"),
            (3 + F.abs(F.randn()) * 5).cast("int").alias("term_years"),
            (0.04 + F.abs(F.randn()) * 0.05).cast("double").alias("interest_rate"),
        )
    )

    # Join on the dense key: loans._idx matches customers.cust_idx exactly
    joined = (
        loans.join(cust, loans["_idx"] == cust["cust_idx"], how="inner")
        .withColumn("monthly_payment", F.col("loan_amount") / (F.col("term_years") * 12))
        .withColumn("loan_to_income", F.col("loan_amount") / F.col("annual_income"))
        .withColumn(
            "p_default",
            1.0 / (1.0 + F.exp((F.col("credit_score") - F.lit(_MIDPOINT)) / F.lit(_SCALE))),
        )
        .withColumn("default_label", (F.rand() < F.col("p_default")).cast("int"))
        # Synthetic group for the illustrative disparity check: random, unrelated to the label,
        # and never a model feature.
        .withColumn("applicant_group", F.when(F.rand() < 0.5, F.lit("A")).otherwise(F.lit("B")))
    )
    features = joined.select(
        "loan_id", "customer_id", "loan_amount", "term_years", "interest_rate",
        "credit_score", "annual_income", "monthly_payment", "loan_to_income", "default_label",
        "applicant_group",
    )
    features.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{catalog}.{schema}.features_engineered")

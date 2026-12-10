# Databricks notebook source
# MAGIC %md
# MAGIC # 01 · Sample: Credit default PD — a fully documented model
# MAGIC
# MAGIC A retail-lending team trains an XGBoost probability-of-default (PD) classifier with data
# MAGIC lineage, evaluates it on a holdout set, registers it to Unity Catalog with a champion alias
# MAGIC and governed tags, serves it with an AI Gateway inference table, and monitors a batch-scored
# MAGIC portfolio with labels.
# MAGIC
# MAGIC This notebook is written as the model's **MRM document**, in the standard order a model
# MAGIC reviewer expects. The section headings cite OSFI Guideline E-23 (2027) as the worked
# MAGIC example; the structure is the same under any regime. The registry harvests this notebook's
# MAGIC markdown and outputs, the run and version descriptions and the tags into the evidence pack,
# MAGIC and the pre-validation agent assesses them against the guideline text. The other three
# MAGIC samples are deliberately thin, to show the contrast.
# MAGIC
# MAGIC **All data is synthetic.** Figures quoted below are computed when the notebook runs.

# COMMAND ----------

dbutils.widgets.text("catalog", "")
dbutils.widgets.text("samples_schema", "")
dbutils.widgets.text("workspace_dir", "")
from databricks.sdk import WorkspaceClient

from osfi_mrm.registry.ownership import require_managed_samples_schema

w = WorkspaceClient()
workspace_dir = dbutils.widgets.get("workspace_dir")
# Samples write only into the schema mrm_setup created and marked as accelerator-owned
# (validated identifiers; fails with "run the mrm_setup job first" otherwise).
catalog, schema = require_managed_samples_schema(
    w, dbutils.widgets.get("catalog"), dbutils.widgets.get("samples_schema"), workspace_dir
)
experiments = workspace_dir.removeprefix("/Workspace") + "/experiments"

# MLflow experiments live under the deployed bundle folder; make sure it exists.
w.workspace.mkdirs(experiments)

# COMMAND ----------

# MAGIC %md
# MAGIC ## 1. Purpose, scope and intended use
# MAGIC *E-23 Principle 1.3 (models are appropriate for their business purposes) and Principle 3.1
# MAGIC (model design: rationale and purpose).*
# MAGIC
# MAGIC - **Business problem.** Estimate the 12-month probability that a retail loan defaults.
# MAGIC - **Decisions informed.** Credit adjudication (approve, refer or decline) and
# MAGIC   expected-credit-loss (ECL) staging for the retail lending portfolio.
# MAGIC - **Population.** Retail loan applicants, with loan terms of 3 to 15 years.
# MAGIC - **Approved uses.** Adjudication support and ECL staging, with a credit officer making the
# MAGIC   final decision.
# MAGIC - **Not approved for.** Pricing, collections, commercial or small-business lending, and any
# MAGIC   population outside retail.
# MAGIC - **Stakeholders.**
# MAGIC   - Model owner: retail credit risk analytics.
# MAGIC   - Model users: credit adjudication and the ECL team.
# MAGIC   - Model reviewer: independent model validation.
# MAGIC   - Model approver: the model risk committee.

# COMMAND ----------

# MAGIC %md
# MAGIC ## 2. Materiality and risk rating
# MAGIC *E-23 Principle 2.2 (model risk rating) and Principle 2.3 (risk management intensity).*
# MAGIC
# MAGIC | Dimension | Rating | Rationale |
# MAGIC |---|---|---|
# MAGIC | Materiality | **HIGH** | Informs lending decisions about individuals across the whole retail book, and feeds ECL |
# MAGIC | Complexity | **MEDIUM** | Gradient-boosted tree ensemble on six tabular features; less transparent than a scorecard |
# MAGIC | Risk tier | **tier_1** | High materiality with medium complexity |
# MAGIC
# MAGIC These ratings are recorded as the governed tags `mrm_materiality`, `mrm_complexity` and
# MAGIC `mrm_risk_tier` on the registered model. The model enters review with
# MAGIC `mrm_review_status = REQUESTED`. A tier-1 model gets the most intensive governance: full
# MAGIC independent review before use, an annual review cycle, and monthly monitoring.

# COMMAND ----------

# MAGIC %md
# MAGIC ## 3. Data
# MAGIC *E-23 Principle 3.2 (data used to develop the model is suitable for the intended use).*
# MAGIC
# MAGIC - **Sources and lineage.** `customers` (applicant attributes) joined to `loans`, then
# MAGIC   engineered into `features_engineered`. The training run logs `features_engineered` as its
# MAGIC   dataset input, so Unity Catalog lineage shows `features_engineered` → `pd_classifier`.
# MAGIC - **Representativeness.** About 95% of the synthetic applicants have prime-range credit
# MAGIC   scores and about 5% sub-prime, which mirrors a retail book. There is no time dimension,
# MAGIC   so the data covers no economic cycle (see section 6).
# MAGIC - **Quality checks.** The next cell checks missing values, value ranges and the default
# MAGIC   rate. The synthetic generator produces no missing values, so no imputation or cleansing
# MAGIC   is applied. In production the same checks run as data-quality monitors on the inputs.
# MAGIC - **Proxies and synthetic data.** All data is synthetic. The label is drawn from a logistic
# MAGIC   function of credit score. `applicant_group` is a random synthetic attribute, used only
# MAGIC   for the illustrative fairness check in section 7 and never as a feature.
# MAGIC - **Privacy.** There is no personal data. Synthetic names are generated with Faker and are
# MAGIC   not used by the model.

# COMMAND ----------

from credit_pd.synth import generate

generate(spark, catalog, schema)
features_table = f"{catalog}.{schema}.features_engineered"
quality = spark.sql(f"""
    SELECT count(*) AS rows,
           sum(CASE WHEN credit_score IS NULL OR loan_amount IS NULL OR interest_rate IS NULL
                    THEN 1 ELSE 0 END) AS rows_with_nulls,
           min(credit_score) AS min_credit_score, max(credit_score) AS max_credit_score,
           min(loan_amount) AS min_loan, max(loan_amount) AS max_loan,
           avg(default_label) AS default_rate
    FROM {features_table}""")
display(quality)
display(spark.table(features_table).limit(5))

# COMMAND ----------

# MAGIC %md
# MAGIC ## 4. Methodology
# MAGIC *E-23 Principle 3.1 (model design and rationale) and Principle 3.3 (development standards).*
# MAGIC
# MAGIC - **Technique.** Gradient-boosted decision trees (XGBoost, 200 trees, depth 6, learning
# MAGIC   rate 0.1) on six features: loan amount, term, interest rate, credit score, monthly
# MAGIC   payment and loan-to-income. The last two are derived features.
# MAGIC - **Alternatives considered.** A logistic-regression scorecard is the benchmark. It is
# MAGIC   more transparent, but it needs manual binning to capture the strongly non-linear effect of
# MAGIC   credit score. Boosted trees capture that effect directly. The loss of transparency is
# MAGIC   mitigated by feature importance and explanation review (section 7).
# MAGIC - **Training design.** 80/20 split, stratified on the default label, with a fixed seed so
# MAGIC   the run can be reproduced. Parameters, metrics, the signature and an input example are
# MAGIC   logged to MLflow.

# COMMAND ----------

# MAGIC %md
# MAGIC ## 5. Performance testing
# MAGIC *E-23 Principle 3.3 (clear standards for performance).*
# MAGIC
# MAGIC The cell below trains on the 80% split and evaluates on the 20% holdout:
# MAGIC - **Discrimination:** AUC and KS.
# MAGIC - **Calibration:** Brier score, and mean predicted PD against the observed default rate.
# MAGIC - **Stability:** PSI of the scores between train and holdout.
# MAGIC
# MAGIC **Acceptance standards for this model:**
# MAGIC - holdout AUC ≥ 0.70,
# MAGIC - KS ≥ 0.30,
# MAGIC - PSI < 0.10,
# MAGIC - mean predicted PD within 2 points of the observed default rate.
# MAGIC
# MAGIC All metrics are logged to the run, and the run and version descriptions quote them.

# COMMAND ----------

import mlflow
from credit_pd.evaluation import GROUP_COLUMN, evaluate, holdout_split
from credit_pd.features import FEATURE_COLUMNS, LABEL_COLUMN
from credit_pd.train import _DEFAULT_PARAMS, log_and_register, train_classifier

uc_model = f"{catalog}.{schema}.pd_classifier"
mlflow.set_experiment(f"{experiments}/credit_pd")

# Build the dataset object here where `spark` is available - needed for data lineage.
# mlflow.data.from_spark records the Delta table as a run input so the UC lineage graph
# shows features_engineered -> pd_classifier.
training_df = spark.table(features_table)
dataset = mlflow.data.from_spark(training_df, table_name=features_table, name="credit_pd_training")

pdf = training_df.toPandas()
X_tr, X_ho, y_tr, y_ho = holdout_split(pdf[[*FEATURE_COLUMNS, GROUP_COLUMN]], pdf[LABEL_COLUMN])
model = train_classifier(X_tr, y_tr)
metrics = evaluate(model, X_tr, y_tr, X_ho, y_ho)
for name, value in metrics.items():
    print(f"{name:32s} {value:.4f}")
version = log_and_register(model, X_ho, y_ho, uc_model, dataset, metrics=metrics,
                           params=_DEFAULT_PARAMS)
print(f"Registered {uc_model} version {version} @champion")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 6. Assumptions and limitations
# MAGIC *E-23 Principle 3.3, and Principle 3.4 (approval despite limitations needs compensating
# MAGIC mitigants).*
# MAGIC
# MAGIC | Assumption or limitation | Impact | Mitigant |
# MAGIC |---|---|---|
# MAGIC | Applicant behaviour is stationary; the data has no economic cycle | Out-of-time and stressed performance are not evidenced | Out-of-time backtest before use; quarterly monitoring of PSI and default rate |
# MAGIC | Synthetic data | Results do not transfer to a real portfolio | Re-develop on production data before any real use |
# MAGIC | Six features only; no bureau or behavioural data | Discrimination is limited by design | Benchmark against the incumbent scorecard during review |
# MAGIC | Calibration not confirmed on the production population | PD may be biased for ECL | Recalibrate on the production population before ECL use |
# MAGIC
# MAGIC Do not use the model outside the retail population (section 1), or when monitoring breaches
# MAGIC the thresholds in section 9.

# COMMAND ----------

# MAGIC %md
# MAGIC ## 7. Explainability and fairness
# MAGIC *E-23 Principle 3.1 (for AI/ML models: transparency, explainability and the potential for
# MAGIC biased outcomes).*
# MAGIC
# MAGIC - **Global explanation.** Feature importance from the tree ensemble (next cell). Credit
# MAGIC   score is expected to dominate, because the synthetic label is driven by it.
# MAGIC - **Local explanation.** For adverse-action reasons, a SHAP review of declined applicants is
# MAGIC   part of the independent review. It is not computed in this sample.
# MAGIC - **Fairness (illustrative).** The ratio of predicted default rates between the two
# MAGIC   synthetic `applicant_group` values is logged as `illustrative_disparity_ratio`. Because
# MAGIC   the group is random, the ratio should be near 1.00. On a real portfolio, run the same check
# MAGIC   on legally permitted attributes or proxies.
# MAGIC - **Human oversight.** A credit officer makes the final decision on every referred or
# MAGIC   declined application.

# COMMAND ----------

import pandas as pd

importance = pd.DataFrame({"feature": FEATURE_COLUMNS,
                           "importance": model.feature_importances_}) \
    .sort_values("importance", ascending=False)
display(spark.createDataFrame(importance))
print(f"illustrative_disparity_ratio = {metrics.get('illustrative_disparity_ratio')}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 8. Implementation
# MAGIC *E-23 Principle 3.5 (deployment with quality and change control).*
# MAGIC
# MAGIC - **Version control.** The model is registered as `pd_classifier` in Unity Catalog, and
# MAGIC   the `champion` alias marks the version in production. A new version must pass review
# MAGIC   before the alias moves to it.
# MAGIC - **Serving.** A Model Serving endpoint serves the champion version, with an AI Gateway
# MAGIC   inference table that captures every request and response.
# MAGIC - **Reproducibility.** The code (this notebook and the `credit_pd` package), the data
# MAGIC   (the logged dataset input), the parameters and the environment (the logged model) are all
# MAGIC   versioned.

# COMMAND ----------

from credit_pd.deploy import endpoint_name, ensure_endpoint, smoke_score
from mlflow import MlflowClient

champion = MlflowClient(registry_uri="databricks-uc").get_model_version_by_alias(uc_model, "champion")
endpoint = endpoint_name(catalog, schema)
ensure_endpoint(w, endpoint, uc_model, champion.version, catalog, schema)
sample = spark.table(features_table).limit(20).toPandas()
print(smoke_score(w, endpoint, sample[FEATURE_COLUMNS].to_dict(orient="records")).predictions[:5])

# COMMAND ----------

# MAGIC %md
# MAGIC ## 9. Ongoing monitoring
# MAGIC *E-23 Principle 3.6 (standards for model monitoring and decommission).*
# MAGIC
# MAGIC The portfolio is batch-scored into `pd_scored`. A label-aware data-quality monitor (next
# MAGIC cell) tracks accuracy, drift and data quality monthly, sliced by credit-score band.
# MAGIC `pd_scored` is recorded as the model's monitored table (`mrm_monitored_tables`), so the
# MAGIC registry credits the monitor as this model's monitoring evidence.
# MAGIC
# MAGIC | Metric | Threshold | Action |
# MAGIC |---|---|---|
# MAGIC | Score PSI against the development sample | ≥ 0.10 investigate; ≥ 0.25 escalate | Review by the model owner; trigger an ad-hoc review if ≥ 0.25 |
# MAGIC | Observed vs predicted default rate | Gap > 2 points for 2 consecutive months | Recalibration review |
# MAGIC | AUC on matured labels | < 0.65 | Escalate to the model risk committee; consider decommissioning |
# MAGIC | Data quality (nulls, ranges) | Any breach | Block scoring of the affected batch |
# MAGIC
# MAGIC **Decommission.** When the model is replaced, the alias moves to the successor, the endpoint
# MAGIC is retired, and the registry keeps the model's history as recently decommissioned.

# COMMAND ----------

from datetime import UTC, datetime

from credit_pd.monitor import create_inference_monitor, create_monitor_tolerantly
from credit_pd.scoring import score_frame

champion_model = mlflow.pyfunc.load_model(f"models:/{uc_model}@champion")
scored = score_frame(champion_model, pdf, champion.version, datetime.now(UTC))
spark.createDataFrame(scored).write.mode("overwrite").option("overwriteSchema", "true") \
    .saveAsTable(f"{catalog}.{schema}.pd_scored")

create_monitor_tolerantly(
    lambda: create_inference_monitor(
        table_name=f"{catalog}.{schema}.pd_scored",
        output_schema=f"{catalog}.{schema}",
        prediction_col="prediction",
        timestamp_col="scored_at",
        model_id_col="model_version",
        label_col="default_label",
        slicing_exprs=["credit_score <= 650", "credit_score > 650"],
        assets_dir=dbutils.widgets.get("workspace_dir") + "/monitoring/credit_pd",
    ),
    "pd_scored",
)

# COMMAND ----------

# MAGIC %md
# MAGIC ## 10. Review and approval
# MAGIC *E-23 Principle 3.4 (independent review and model approval). Later stage; not completed by
# MAGIC the developer.*
# MAGIC
# MAGIC The model owner (or developer) first requests review of the version with **Request review**
# MAGIC on the app's Model page; that request, in `signoff_submissions`, names the submitter, who
# MAGIC cannot decide on the version. No decision can be recorded without it.
# MAGIC
# MAGIC The model reviewer assesses conceptual soundness and performance independently, and reports
# MAGIC findings with a recommendation. The model approver then records **approve**, **condition**
# MAGIC (approve with conditions or compensating mitigants) or **reject**. Both decisions go in the
# MAGIC registry's `signoff_decisions` table, and the app's Sign-off view shows the state. Until
# MAGIC then, this version's sign-off state is `pending`.

# Risk appetite (E-23 1.2, 2.2)

E-23 asks that the MRM framework "reflects the institution's risk appetite for model risk"
(Principle 1.2) and that "in cases where model risk falls outside the institution's risk
appetite, the institution should establish appropriate remediation actions" (Principle 2.2).
The accelerator measures a published appetite against the approved inventory on every refresh.

## How it works

1. **The statement.** Limits live in a YAML file per statement in
   `src/osfi_mrm/appetite/statements/`. The shipped file is a **synthetic sample**
   (`sample_model_risk_appetite.yaml`, from the fictional statement in
   [samples/risk-appetite-statement.md](samples/risk-appetite-statement.md)). Replace it with
   your board-approved limits.
2. **The facts.** `model_facts` is one row per inventoried model (tier, origin, served, approval,
   residual risk, review triggers, breaches, open conditions, findings, exposure). The governed
   `mrm_metrics` metric view is built on it, for Genie, dashboards and alerts.
3. **The measure.** The refresh job's `risk_appetite` task counts the models matching each limit
   (`scope` and `match`, in the rule DSL over `model_facts`), or their share of the scope, compares
   it with the threshold, and writes `appetite_status`, `appetite_scope` (the models behind each
   number) and `appetite_history` (the trend).
4. **The response.** Every limit has a mode, like a serverless budget policy:

   | Mode | When the limit is exceeded |
   |---|---|
   | `alert` | Email the `appetite_emails` recipients (one Databricks SQL alert per registry) |
   | `block` | Also refuse approvals (approve / condition) of models in the limit's scope until a remediation plan is recorded. Rejections are never blocked |

5. **Remediation.** **Record remediation** on the app's Risk appetite page, or
   `POST /api/appetite/remediations` with the plan and a due date. It is a decision
   (`role = committee`, `decision = remediate`) attributed to the signed-in user, append-only, in
   `signoff_decisions`. A blocking limit stops blocking once a plan is recorded after the breach
   started.

## A limit

```yaml
- id: tier1_high_residual
  title: Tier 1 models whose approved residual risk is high
  statement_ref: "4.3"          # the section of your statement
  measure: count                # count, or share (of the models in scope)
  scope: {field: risk_tier, op: eq, value: tier_1}
  match: {field: residual_risk, op: eq, value: high}
  operator: lte                 # lte, lt, gte, gt, eq
  threshold: 2
  mode: block                   # alert or block
```

The fields `scope` and `match` can use are listed in `osfi_mrm.appetite.limits.FACT_FIELDS`. For
exposure-weighted reporting, tag models with `mrm_exposure` (a number, for example the portfolio
size the model drives).

## Email

Set the bundle variable `appetite_emails` (comma-separated). The refresh creates or updates one SQL
alert, "MRM risk appetite breach (<catalog>.<schema>)", that emails them when any limit is exceeded,
and again when all limits are back within appetite.

```bash
databricks bundle deploy --var catalog=<catalog> --var appetite_emails="cro@<your-domain>"
```

## Ask

`appetite_summary()` (UC function) and the Genie space answer "Are we within our model risk
appetite?" and "Which models put us outside appetite?".

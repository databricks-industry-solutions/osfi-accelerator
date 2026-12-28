# Demo guide: OSFI E-23 evidence to decision, with the credit PD sample

*For technical champions who will run or repeat the demo. About 30 minutes, plus preparation.*

The story follows one path: **E-23 obligation → evidence already on the platform (Unity Catalog,
MLflow, Model Serving, monitoring) → visible gaps → independent human decision → risk reporting
→ controlled pilot**, using the credit default (PD) sample model, `pd_classifier`.

## Preparation (the day before)

1. **Install.** Deploy the bundle and run the install job (see the [README](../README.md#install)):

   ```bash
   databricks bundle deploy --var catalog=<catalog>
   databricks bundle run osfi_mrm_install --var catalog=<catalog>
   databricks bundle run sample_models --var catalog=<catalog> --var llm_endpoint=<endpoint>
   databricks bundle run mrm_refresh --var catalog=<catalog>
   databricks bundle run mrm_registry --var catalog=<catalog>   # restart the app
   ```

   The install job runs `setup`, `mrm_refresh` and `mrm_validate` only; the demo needs the
   samples, so run `sample_models` and then `mrm_refresh`. The first samples run took about
   25 minutes in testing, mostly waiting for the credit PD serving endpoint.

2. **Warm the SQL warehouse** a few minutes before the demo by opening the app's Overview, so the
   first page does not wait for the warehouse to start.

3. **Two extra users.** Separation of duties refuses the model owner and the model developer, and
   for the samples that is whoever ran the `sample_models` job. You need a **reviewer** and an
   **approver** who are two other people (or test users). Give each of them:

   | Grant | On |
   |---|---|
   | `CAN_USE` | The app (`mrm-registry-<target>`) |
   | `CAN_USE` | The SQL warehouse |
   | `USE CATALOG`, `USE SCHEMA`, `SELECT` | The catalog and the registry schema (default `mrm_registry`) |
   | `CAN_RUN` | The "MRM Registry" Genie space (for Ask MRM) |
   | `CAN_VIEW` | The "MRM executive" dashboard |

   They do **not** need `MODIFY` on `signoff_decisions`, `signoff_conditions`, `signoff_conditions_met`,
   `signoff_submissions` or `control_attestations`: the app checks
   each decision as the signed-in user and writes it with its own service principal, which the
   setup job grants. Do not grant people `MODIFY` on those tables. See
   [L300-security-and-data-flows.md](L300-security-and-data-flows.md) for the full table.

4. **Optional: guideline text and pre-validation.** To show cited verdicts, download the E-23
   PDF from the source listed in [`guidelines/MANIFEST.md`](../guidelines/MANIFEST.md), then:

   ```bash
   databricks fs cp CA_OSFI_E-23_Model-Risk-Management_2027.pdf \
     dbfs:/Volumes/<catalog>/mrm_registry/guidelines/raw/
   databricks bundle run mrm_load_guidelines --var catalog=<catalog>
   databricks bundle run mrm_prevalidate --var catalog=<catalog>
   ```

   For on-demand pre-validation from the app, the presenter also needs `CAN_QUERY` on the
   foundation model endpoint (`llm_endpoint`, blank by default: set it to turn the pre-check on) and
   `READ VOLUME` on the `guidelines` volume for the highlighted citation images.

5. **Rehearse once as each user.** Open the app in a private window as the reviewer and as the
   approver, and check that the Overview loads for both.

## Walkthrough

### 1. Overview: one inventory

Open the app. The **Overview** shows the figures Models, Served, High-severity gaps, Pending
sign-off and Not in inventory, then the **Model inventory** sorted by worst gap severity. Point out
that the models arrived from their configured scope: registered Unity Catalog models need no tags,
and only an experiment-only model (the claims GLM sample) opts in with a tag.

*Expected:* five sample models. Credit PD (`credit_pd`) is served and `tier_1`.

### 2. The credit PD evidence pack

Select **credit_pd**. The Model page is the evidence pack: description, version history,
training notebook, parameters and metrics, signature, data inputs, lineage, the inventory record
with the E-23 Appendix 1 fields, who uses the model (from system tables, when the job could read
them), findings, monitoring and sign-off. Every
item came from Unity Catalog, MLflow, Model Serving or monitoring; nobody typed it in. Use
**Evidence pack (print / PDF)** to show the printable form.

*Expected:* the findings table lists each gap with its severity, the E-23 requirement and the
rule id.

### 3. The owner requests review, and cannot approve their own model (independence)

As the presenter (the model owner and developer of the samples), click **Request review** in the
sign-off section of the Model page, with an optional note.

*Expected:* "Review of version … requested by" your name. Every decision on this version records
you as `submitted_by`, taken from this request; a decision with no request is refused with
"No review request for this version".

Then open **Record a decision**, choose role *Model reviewer*, decision *Approve*, type a
rationale and **Record decision**.

*Expected:* refused with "Separation of duties: the model owner cannot review or approve their
own model." (or the developer message, if the owner differs). E-23 3.4 asks for review that is
independent of development.

### 4. The reviewer recommends

As the **reviewer** user, record role *Model reviewer*, decision *Approve with conditions*, with a
rationale and one condition (for example "Recalibrate on a through-the-cycle sample").

*Expected:* recorded, with the reviewer's own identity shown in **Decision history**.

### 5. The approval is blocked by risk appetite (limit 4.1, block mode)

As the **approver** user, record role *Model approver*, decision *Approve with conditions*. Fill
in the rationale, a condition, the **condition owner** and **conditions due** date, the
**approved uses**, the **residual risk** and the next review date (pre-filled with the tier 1
maximum of 365 days).

*Expected:* refused with "Out of risk appetite: limit 4.1 'Tier 1 models in production without a
current approval' is exceeded and set to block approvals in its scope. Record a remediation plan
on the Risk appetite page first (E-23 1.2, 2.2)."

### 6. Record remediation

Open **Risk appetite**. Limit **4.1** shows *exceeded*, mode *block*, "blocking approvals". Note
the banner: this statement is the synthetic sample. Click **Record remediation**, describe the
action and accountable owner in the plan prompt, then accept or change the due date.

*Expected:* the plan, who recorded it and its due date appear in the Remediation column, and 4.1
stops blocking. In the sample `committee_group` is empty, so anyone who can open the app may
record it; in a pilot, set it to your committee's group.

### 7. The approver approves with conditions

Back on credit PD, the approver submits the same decision again.

*Expected:* recorded. The sign-off state becomes conditional, and **Conditions** lists the
condition with its owner, due date and a **Mark met** button. The decision stores the open
findings and the rule-pack version it was made on, and the approver as `decided_by` (from the app
proxy, `identity_source = app_proxy_header`). The standalone demo publishes no evidence packs, so
`is_approved()` stays false for this version: the deployment gate needs an evidence hash on the
decision that matches the current pack.

### 8. E-23 and SR 26-2 on the same evidence

Open **Frameworks**, choose the credit PD model in the **Model** picker, and open the E-23
(2027) map and then **SR 26-2 — Revised Guidance on Model Risk Management**. Both read the same
rule results through 26 universal controls, so no evidence is collected twice. Documentary
controls with no rule are *pending* until an independent person attests them with **Attest** in
the controls section of the Model page (the app writes that row too, with its service principal;
people need no `MODIFY`).

*Say:* every map is labelled **draft** until your MRM function approves it. The E-23 map is
written by hand; the SR 26-2 map and the other 18 were drafted by an agent for review.

### 9. Pre-validation with citations (only if step 4 of preparation was done)

On the credit PD page, choose **Pre-validate**, pick E-23 in **Assess against** and run it. A
planner maps E-23's sections onto MRM domains. Domain specialists assess in parallel and return
advisory verdicts (`ready`, `strengthen`, `missing`, `over_indexed`, `deferred`,
`not_applicable`) with guideline citations where valid. The app labels verdicts without surviving
citations uncited; reviewers must check those before relying on them. Click an available citation
to inspect the highlighted passage.

*Say:* the verdicts are advisory. They never become gap findings and never change a decision.
On-demand results are not stored; the `mrm_prevalidate` job stores them for the evidence pack.

### 10. Ask MRM (Genie)

Open **Ask MRM**. Genie runs as the signed-in user and shows the SQL behind each answer. Start with
the built-in questions, then questions from the space's benchmark set:

- Which models have high severity gaps?
- Which served models have no monitoring?
- Which models are waiting for sign-off?
- Are we within our model risk appetite?
- Which models put us outside appetite?
- How many models do we have by risk tier?

### 11. Executive dashboard

Open the **MRM executive** AI/BI dashboard: Models, Approved, Due for review, High-severity
findings, models and approvals by risk tier, open findings over time, and the risk appetite
table. The same figures feed the `mrm-board-pack` Genie One skill, which drafts the board pack;
the committee records the approved pack with **Record approved board pack** on the Risk appetite
page.

### Close: a controlled pilot

Propose a bounded pilot: one or two of your model schemas added to `discovery_scopes`, your
reviewer and approver groups, and your own appetite limits. Measure inventory coverage, evidence
completeness and the review backlog.

## Known sample limitations

Say these before someone asks:

- **Blank risk tiers on three of five models.** Only credit PD and the capital simulation carry
  `mrm_risk_tier`. The claims GLM, the severity model and the underwriting agent show no tier,
  which is itself a finding the registry reports.
- **US-style underwriting sample.** The GenAI underwriting agent uses US mortgage terms (FICO,
  DTI, conventional / FHA / jumbo products). It shows the mechanism, not Canadian policy.
- **Single-day trend.** The "Open findings over time" tile and the appetite trend need several
  refreshes. Right after install they show one point.
- **Approval counts need evidence packs.** The dashboard's Approved figure, the metrics and the
  appetite limits count a version as approved only when it passes the deployment gate, which needs
  an evidence hash on the decision equal to the published pack. The standalone demo publishes no
  packs, so the conditional approval in step 7 shows as `conditional` in the app but Approved stays
  0, and limit 4.1 stays *exceeded* after the next `mrm_refresh` run. Recording the remediation
  plan in step 6 is what stops 4.1 blocking.
- **Synthetic appetite.** The limits come from a fictional institution's statement.
- **Draft framework maps.** As said in step 8.

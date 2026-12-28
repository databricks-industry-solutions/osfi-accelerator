# Requirements

What the accelerator must do, why, and where each requirement is met. This is the single
statement of scope: if a component does not serve a requirement below, it does not belong in the
repository. Rule-level detail is in [e23-mapping.md](e23-mapping.md); the interactive,
section-by-section view is [e23-guide.html](e23-guide.html).

Design rules that apply to everything:

- **D1 Native first.** Use Unity Catalog, MLflow, Model Serving, Lakehouse Monitoring, SQL alerts,
  metric views and Genie as they are. State lives in UC tags, Delta tables and views; reads are UC
  functions. No parallel workflow engine.
- **D2 Read, don't impose.** The harvest reads model assets and never changes them. The writes are
  the registry's own tables, the app's one append-only decision log (`signoff_decisions`), and
  the governance tags that `decommission_model()` / `register_external_model()` set when called.
- **D3 One call per action.** Approving, exempting, remediating, decommissioning and registering an
  external model are each one click or one API / function call.
- **D4 On behalf of the user.** The app runs every read and every check as the signed-in user;
  Unity Catalog grants decide who sees, and group membership and independence rules decide who
  decides. Sign-off writes run with the app's service principal, the one identity that can write
  the decision tables (sign-off data contract 0.3, rule 6), attributed to the verified user.
- **D5 Agents draft, people decide.** AI features (pre-validation) are advisory and never change a
  finding or a decision.
- **D6 Synthetic only.** Everything in the repository (samples, appetite statement, data, names) is
  synthetic. Customers load their own in their workspace.

## R1 Inventory (E-23 2.1, Appendix 1)

| # | Requirement | Met by |
|---|---|---|
| R1.1 | Identify and track every model in use, including vendor and off-platform models | Discovery over configured scopes; `register_external_model()` for metadata-only UC models |
| R1.2 | Survey for models not yet inventoried, and track exemptions | `coverage_gaps`; **Approve exemption** (`decision = exempt`) |
| R1.3 | Keep decommissioned models in the inventory for a set period | `mrm_status=decommissioned` + `mrm_retain_until`; `retired_models` archive |
| R1.4 | Record the Appendix 1 fields for every model | `model_inventory` + decisions; the **E-23 Appendix 1 record** checklist on the Model page |
| R1.5 | Know who uses each model, and tell them when it is decommissioned (3.6 "alerting all relevant stakeholders", "monitoring downstream effects") | `model_consumers` from `system.serving.endpoint_usage`, `system.access.table_lineage` and Delta Sharing; one SQL alert per decommissioned model emails its users while use continues |

## R2 Evidence and findings (E-23 3.2–3.6)

| # | Requirement | Met by |
|---|---|---|
| R2.1 | Harvest lineage, serving, monitoring and evaluation evidence per model | Refresh job → `lineage_edges`, `monitoring_snapshots`, `model_documentation` |
| R2.2 | Check the evidence with deterministic, versioned rules numbered by E-23 principle | `osfi_e23` rule pack (YAML) → `gap_findings`; eight evidence dimensions |
| R2.3 | Breach thresholds and contingency for served models | SQL alerts on the model's tables; `mrm_fallback` tag |
| R2.4 | Controlled deployment | MLflow deployment jobs; `champion` alias |
| R2.5 | Documentation required by tier | `tier_policy.required_documentation` |
| R2.6 | Pre-deployment security and operational risk (3.5; OSFI B-13, E-21) | Endpoint access, AI Gateway guardrails, rate limits, inference logging and external provider harvested and checked by rules; a `security` attestation, required per tier (`tier_policy.security_attestation`: off, alert or block); the `mrm-security-assessment` skill drafts the assessment from `security_evidence()` |

## R3 Risk rating and intensity (E-23 2.2, 2.3)

| # | Requirement | Met by |
|---|---|---|
| R3.1 | Every model has a risk rating, provisional until an approver confirms it | `mrm_risk_tier` tag; `rating_status` in `signoff_status` |
| R3.2 | Intensity scales with the rating: review interval, approval authority, documentation | `tier_policy`, enforced at sign-off with `is_account_group_member()` |

## R4 Review and approval (E-23 3.1, 3.4)

| # | Requirement | Met by |
|---|---|---|
| R4.1 | Independent review: the owner and developer cannot review or approve; the reviewer cannot approve | Sign-off write path (`POST /api/signoff/decisions`) |
| R4.2 | Approval affirms the rating and residual risk, with approved uses, limitations, conditions or justification, and a next review date; conditions have an owner and a due date and are tracked until met | `signoff_decisions` (append-only, written by the app's service principal and attributed to the user, with the findings and evidence hash it was made on); `signoff_conditions`; **Mark met** |
| R4.3 | Review triggers: new version, schedule, monitoring breach, data change, rating change, evidence change | `signoff_status.review_trigger`; `stale` when the evidence pack hash changed |
| R4.4 | Approval is checkable natively (deployment gates, Genie, MCP), and fails closed | UC functions `is_approved()` (contract section 6: latest approver decision approves and its evidence hash matches the current pack, plus the review triggers), `get_signoff()`, `list_models_due_for_review()`; any latest approver decision other than `approve` or `condition` is `rejected` |
| R4.5 | Reviewers get an advisory check of documentation against a guideline's text, cited | Agentic pre-validation (optional; D5) |
| R4.6 | Other sign-off systems can write the same decisions | The sign-off data contract 0.3 ([signoff.md](signoff.md#sign-off-data-contract-03)): `evidence_packs` from a configured source, read only; `source_system`, `identity_source`; the latest approver row counts whichever system wrote it |
| R4.7 | No person can alter the decision record from SQL | Only the app's service principal holds `MODIFY` on `signoff_decisions`, `signoff_conditions`, `signoff_conditions_met`, `signoff_submissions` and `control_attestations` (granted by setup); people hold `SELECT` ([signoff.md](signoff.md#who-can-write-the-decision-tables)) |

## R5 Risk appetite and reporting (E-23 1.2, 2.2)

| # | Requirement | Met by |
|---|---|---|
| R5.1 | Measure the published appetite against the approved inventory | Appetite limits (YAML) → `appetite_status` / `appetite_history`; `mrm_metrics` metric view |
| R5.2 | Respond to exceedance: alert, or block approvals until a remediation plan is recorded | `mode: alert` (email via one SQL alert) or `block`; **Record remediation** |
| R5.3 | Consistent reporting with point-in-time history | `mrm_metrics`, `findings_history`, `scorecard_history`, Genie space |
| R5.4 | Board / senior-management reporting (1.1): an executive view, a drafted pack, and a recorded committee approval | MRM executive dashboard; `mrm-board-pack` Genie One skill over `board_summary()`, `appetite_summary()`, `material_changes()`; **Record approved board pack** (`POST /api/appetite/board-reports`) |

## R6 Explain and present

| # | Requirement | Met by |
|---|---|---|
| R6.1 | Show any model's evidence, findings and decisions to its reviewers | The MRM app (Overview, Model, Coverage, Sign-off, Risk appetite, Guidelines, Ask) |
| R6.2 | Walk one model through training, evaluation, review, approval, serving and monitoring | [model-lifecycle.md](model-lifecycle.md) and the app's Walkthrough; [e23-guide.html](e23-guide.html) remains a standalone framework reference |
| R6.3 | A two-page customer brief whose claims match the code | [solution-brief.pdf](solution-brief.pdf) |

## Out of scope (the institution's process)

Resourcing and the board's own deliberation (1.1), setting the appetite itself (1.2), the rating
methodology (2.2), and the security function's own testing (penetration tests, threat modelling,
vendor due diligence). The accelerator evidences, drafts and records; people decide. Consumers
outside Databricks are visible only through Delta Sharing or as endpoint callers.

---
name: mrm-board-pack
description: Draft the quarterly board or senior-management model risk report (OSFI E-23 1.1, 1.2) from the MRM registry - inventory, risk profile, lifecycle health, risk appetite, changes and exceptions - with every figure traced to its query. Use when asked for the board pack, the MRM quarterly report, or a model risk summary for the risk committee.
---

# MRM board pack

Draft the model risk section of a board or risk-committee pack from the MRM registry. The pack
reports facts the registry holds; it never invents, estimates or extrapolates a figure. The
committee approves the final version in the MRM app.

## Inputs

Ask for anything missing, then confirm before drafting:

- **Registry**: the catalog and schema of the MRM registry (for example `main.mrm_registry`).
  Every function and table below is in that schema.
- **Period**: the reporting period label (for example `2026-Q4`) and its **start date**.

## Gather (read-only)

Run these, as the user, and keep each result and the statement that produced it:

1. `SELECT <registry>.board_summary()` — models, approvals, reviews due, breaches, findings, by
   tier and origin.
2. `SELECT <registry>.appetite_summary()` — every limit of the published risk appetite: actual vs
   limit, status, mode, and since when it is exceeded.
3. `SELECT <registry>.material_changes(DATE '<period start>')` — decisions, exemptions,
   remediation plans and retirements in the period.
4. Trend, from `<registry>.scorecard_history`: models with a high-severity finding and open
   findings at the first and last snapshot of the period.
5. Optional detail from the `<registry>.mrm_metrics` metric view (use `MEASURE()`), for example:

   ```sql
   SELECT `Risk tier`, MEASURE(`Approval rate`) FROM <registry>.mrm_metrics GROUP BY ALL
   ```

If a function returns an empty string or a table is missing, say so in the pack; do not fill the gap.

## Write

Follow [references/board-pack-template.md](references/board-pack-template.md). Rules:

- Lead with the answer: within appetite or not, and the one or two things the committee must decide.
- Every number carries its source in a footnote (the function or query above).
- Name exceeded limits by their statement reference (for example "limit 4.1"), with the actual
  value, the limit, the mode (alert or block) and the remediation plan if one is recorded.
- If the appetite is `sample_model_risk_appetite`, state that the limits are a synthetic sample,
  not the institution's approved appetite.
- Plain language for a board: no table names in the body, no jargon; keep the source detail in
  the footnotes.
- Mark the draft "DRAFT — for committee review".

## Hand off

Give the user the draft. Tell them that after review the committee records approval in the MRM app
(**Risk appetite → Record approved board pack**, with the period, a link to the final pack and its
summary), or with `POST /api/appetite/board-reports`. The skill never records approval itself.

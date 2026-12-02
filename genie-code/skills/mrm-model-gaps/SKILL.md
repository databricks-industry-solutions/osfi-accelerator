---
name: mrm-model-gaps
description: >-
  For a model under development (catalog.schema.model), read its deterministic rule findings,
  its latest agentic pre-validation verdicts and its harvested documentation from the MRM registry,
  and propose the concrete change that would close each one: which description to write, which
  governed tag to set, or which MLflow logging call to add. Never invents evidence. Use when a
  developer asks "what is missing for my model" or "how do I close these gaps".
---

# MRM model gaps

Help a developer close the evidence gaps on their own model. It reads three registry tables in
`<catalog>.<registry_schema>`. Ask for the location if you do not know it.

| Table | What it says |
|---|---|
| `gap_findings` | **Deterministic** rule findings: `rule_id`, `guideline`, `requirement`, `severity` (`info` < `warn` < `high`), `message`, `detail` |
| `prevalidation_latest` | **Advisory** verdicts from the pre-validation agent, per guideline requirement: `verdict` (`ready`, `strengthen`, `missing`, `over_indexed`, `deferred`, `not_applicable`), `anchor`, `requirement`, `evidence`, `next_step`, `element_ids`, `cited` |
| `model_documentation` | What was harvested: `model_description`, `version_description`, `run_description`, tags, `params`, `metrics`, `artifacts` (flavors and signature), `notebook` cells, `data_dependencies` (JSON columns) |

## Procedure

1. Confirm the exact `model_key`. It is the Unity Catalog full name, or the
   `catalog.schema.exp:<experiment>@<id>` key of an experiment-only model.
2. Query the three tables for that key:

   ```sql
   SELECT severity, rule_id, guideline, requirement, message, detail
   FROM <registry>.gap_findings WHERE model_key = :model_key;
   SELECT guideline, domain, anchor, verdict, requirement, evidence, next_step, cited
   FROM <registry>.prevalidation_latest WHERE model_key = :model_key AND verdict IN
     ('missing', 'strengthen');
   SELECT * FROM <registry>.model_documentation WHERE model_key = :model_key;
   ```

3. For each finding (highest severity first), then each `missing` or `strengthen` verdict, propose
   one concrete change. Use the mapping in `../mrm-notebook-scaffold/references/notebook-contract.md`:
   - `data_lineage`: add `mlflow.log_input(...)` for the training table.
   - `champion_alias`: `set_registered_model_alias(name, "champion", version)`.
   - `model_type`, `ownership`: the tag or owner to set.
   - `monitoring`: create a data-quality monitor and set `mrm_monitored_tables`.
   - `eval_evidence`: run `mlflow.genai.evaluate`.
   - Documentation verdicts: the section of the registered-model description, version
     description, run description or notebook that should cover the requirement, and what it
     must say. Use the verdict's `next_step` and the cited passage.
4. Group the proposals by where the change goes: notebook, registration cell, tags, or monitoring.
   Give code where it helps.
5. Remind the developer that changes show after the next **refresh**, and that verdicts change
   only after the next **pre-validate** run.

## Rules

- Use only rows you queried. If a table is empty or missing, say so, and do not guess what it
  would contain.
- Keep the two kinds apart. Findings are rule results; verdicts are advisory. Never call a
  verdict a finding, and never call either a compliance determination.
- Do not propose writing evidence that is not true, such as metrics that were never computed or
  reviews that never happened. Propose the work that produces the evidence.
- `deferred` verdicts are later-stage items (independent review, approval, production
  monitoring). Do not turn them into developer tasks.

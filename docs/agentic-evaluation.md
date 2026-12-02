# Agentic evaluation

The accelerator evaluates models in two ways, and keeps them separate:

| | Deterministic rules | Agentic pre-validation |
|---|---|---|
| Question | Does the platform hold the evidence E-23 expects? | Does the model's documentation and evidence address each requirement in the guideline text? |
| Reads | Harvested evidence (inventory, lineage, monitoring, sign-off) | The same evidence, **plus** the developer's documentation (descriptions, tags, run parameters and metrics, notebook markdown) and the guideline text |
| Engine | The rule packs (`src/osfi_mrm/rules/packs/`) | A planner and parallel domain specialists on a foundation model endpoint |
| Output | `gap_findings` (severity `info` / `warn` / `high`) | `prevalidation_findings` (verdicts per requirement, cited to the guideline) |
| Status | Authoritative findings, reproducible run to run | Advisory: a developer-stage readiness view, not a validation |
| Runs | Every refresh | On demand (job **OSFI MRM - pre-validate (optional)**) |

The agent never raises a gap finding and never changes a rule. Agents reach the deterministic side
only through the agent-to-rule path ([rule-packs.md](rule-packs.md)): a proposed rule becomes a
finding only after a person reviews it and adds it to a pack in Git.

## 1. Load the guideline corpus

Upload guideline PDFs to `/Volumes/<catalog>/<registry_schema>/guidelines/raw/`. Name each file
after its guideline, for example `CA_OSFI_E-23_Model-Risk-Management_2027.pdf`, then run:

```bash
databricks fs cp <file>.pdf dbfs:/Volumes/<catalog>/<registry_schema>/guidelines/raw/
databricks bundle run mrm_load_guidelines --var catalog=<your_catalog>
```

The job **OSFI MRM - load guidelines (optional)** (`notebooks/10_load_guidelines.py`) parses every
PDF with `ai_parse_document` into `guideline_elements` and `guideline_sections`. It then creates
the table functions `list_guidelines()`, `get_guideline_sections(guideline_name)` and
`get_guideline_section(guideline_name, section)`. Both the pre-validation agent and the
propose-rules job read the guideline through these functions. The corpus is rebuilt from the
folder on every run.

## 2. Pre-validate models

```bash
databricks bundle run mrm_prevalidate --var catalog=<your_catalog> \
  --params guideline_name=CA_OSFI_E-23_Model-Risk-Management_2027,model_keys=<catalog.schema.model>
```

Leave `model_keys` blank to assess every registered model in the registry. For each model,
`notebooks/11_prevalidate.py` runs these steps:

1. **Assemble the submission** (`osfi_mrm.prevalidation.submission`). It includes the registry
   evidence (inventory row, lineage, monitoring snapshots, open rule findings, sign-off decisions)
   and the documentation read from MLflow and the workspace:
   - the registered-model and version descriptions and tags,
   - the training run's description (`mlflow.note.content`), parameters, metrics, tags and dataset
     inputs, and
   - the markdown cells of the notebook that trained the model.

   Long fields are truncated so that the submission fits the model's context window.
2. **Plan** (`osfi_mrm.prevalidation.engine.plan`). One model call maps the guideline's real table
   of contents onto six MRM domains: governance; data; development; testing; review, deployment
   and documentation; and fairness. Sections with no assessable requirement are dropped. Section
   ids that are not in the table of contents are ignored. The planner also judges from the model's
   purpose whether it is fairness-sensitive. If the guideline has no fairness section, the fairness
   specialist then reads adjacent data, governance and development sections.
3. **Assess.** One specialist per dispatched domain runs in parallel. Each specialist receives the
   text of its assigned sections, fetched up front, together with the submission. It breaks each
   section into testable requirements and assigns one verdict to each:

   | Verdict | Meaning |
   |---|---|
   | `ready` | Direct, sufficient evidence in the submission |
   | `strengthen` | Addressed, but thin or partial |
   | `missing` | A development-stage requirement with no evidence |
   | `over_indexed` | Disproportionate effort for the requirement |
   | `deferred` | A later-stage control (independent review, approval, in-production monitoring), so not a developer gap yet |
   | `not_applicable` | Out of scope for this kind of model |

4. **Ground.** Every requirement is checked. Its section must be one the specialist was given,
   and its verdict must be one of the six. Its `element_id` citations are filtered to ids that
   occur in that section. A requirement with no valid citation is kept with `cited = false`, and
   the app labels it "uncited". Requirements that fail the section or verdict checks are dropped,
   and the number dropped is recorded in the run's notes.
5. **Summarize.** An editor call writes the scope, a point of view and a confidence note. It uses
   only the specialists' notes and the verdict counts.

Model calls use the bundle's `llm_endpoint` (default `databricks-claude-sonnet-4-6`). If one
specialist fails, its domain records a caveat and the run continues.

## 3. Read the results

- **App.** The Model page has an **Agentic pre-validation** section, which is included in the
  printed evidence pack. It shows the latest successful run (guideline, endpoint, verdict counts,
  point of view and confidence note) and every requirement with its verdict, evidence, next step
  and citations.
- **SQL.** `prevalidation_latest` holds the findings of the newest successful run per model,
  version and guideline. `prevalidation_runs` keeps every run, including failed runs and their
  errors.

The output is advisory. It is not an independent model review, effective challenge, or a
compliance determination. The model reads self-declared fields (descriptions, tags) as
assertions.

## Example: the credit PD sample

In a test against the shipped E-23 PDF, the sample credit PD classifier was assessed on 58
requirements across all six domains:

- 36 `missing`, 16 `strengthen`, 5 `deferred` and 1 `not_applicable`.
- All 58 requirements kept a valid citation after grounding.

The many `missing` verdicts are expected. The sample's descriptions are empty and its notebook has
one line of markdown. The agent pointed at exactly what E-23 Principle 3.2 and the model-design
section expect a developer to write down: data representativeness, quality checks, cleansing,
privacy, rationale and explainability.

## Extending

- **Another guideline.** Load its PDF and pass its `guideline_name`. The domains and verdicts are
  guideline-agnostic.
- **More documentation.** Add a reader to `collect_documentation`, for example model cards from a
  volume, and the agent sees it on the next run.
- **From verdict to rule.** When pre-validation keeps reporting the same `missing` requirement
  across models, and the evidence for it can be harvested, write a rule for it. You can also run
  the propose-rules job on that section.

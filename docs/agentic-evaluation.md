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

## 1. Load the guideline catalog and corpus

`guidelines/MANIFEST.md` is the **guideline catalog**. It lists 20 supervisory guidelines and AI-risk
frameworks across Canada, the US, the UK, the EU, Singapore, Australia, Japan, Brazil, South Africa
and NIST. Each entry has its regulator, jurisdiction, publication and effective dates, its status
(current or superseded) and the edition it supersedes. The `guideline` column is the key used
everywhere: the PDF file name, the rule packs, pre-validation results and the app's picker. Keep a
superseded edition as its own entry, so a model can be compared across editions.

PDFs are not committed. Download each one from its source and name it `<guideline>.pdf`. Then put
it in the `guidelines` volume, or in `guidelines/pdfs/` before deploying, and run the load job:

```bash
databricks fs cp <guideline>.pdf dbfs:/Volumes/<catalog>/<registry_schema>/guidelines/raw/
databricks bundle run mrm_load_guidelines --var catalog=<your_catalog>
```

The job **OSFI MRM - load guidelines (optional)** (`notebooks/10_load_guidelines.py`) runs these
steps:

1. Loads the catalog into `guideline_catalog`, marking which entries have a loaded PDF.
2. Parses each **new or changed** PDF with `ai_parse_document`. Every element is stored with its
   page, its bounding box and a rendered image of its page. This is what powers citation
   highlighting.
3. Rebuilds the section index and the functions `list_guidelines()`,
   `get_guideline_sections(guideline_name)` and `get_guideline_section(guideline_name, section)`.

Re-run **setup** after the first load, so that the Genie space picks up `guideline_catalog`.

## 2. Pre-validate models

There are two ways to run pre-validation. Both use the same agent code (`apps/mrm/mrm_agent`), so
they produce the same verdicts.

- **On demand, in the app.** Open a model and pick any loaded guideline. The picker groups
  guidelines by jurisdiction, lists current editions first and marks superseded ones. Select
  **Pre-validate** to watch each domain specialist start and finish, then read the grounded results.
  This is the quick way to switch between regimes. On-demand results are shown and can be printed,
  but they are not saved.
- **As a job, for the estate.** This writes results to the registry:

```bash
databricks bundle run mrm_prevalidate --var catalog=<your_catalog> \
  --params guideline_name=CA_OSFI_E-23_Model-Risk-Management_2027,model_keys=<catalog.schema.model>
```

Leave `model_keys` blank to assess every registered model in the registry. For each model,
`notebooks/11_prevalidate.py` runs these steps:

1. **Assemble the submission** (`mrm_agent.submission`). It includes the registry evidence
   (inventory row, lineage, monitoring snapshots, open rule findings, sign-off decisions) and the
   model's harvested documentation (`model_documentation`):
   - the registered-model and version descriptions and tags,
   - the training run's description (`mlflow.note.content`), parameters, metrics, tags and dataset
     inputs, and
   - the version history, flavors and signature, and
   - the markdown cells of the training notebook, plus code cells' text outputs when the model was
     trained by a job.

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

- **App, Model page.** The page is the model's **evidence pack**, laid out in MRM document order:
  1. Executive summary, model history and submission.
  2. Developmental history.
  3. The training notebook.
  4. Artifacts, parameters, metrics, signature, data dependencies and lineage.
  5. Inventory, rule findings, monitoring, sign-off and agentic pre-validation.

  Each section carries guidance on what it should contain and how to fill it. The guidance lives in
  one regime-neutral markdown file, `apps/mrm/mrm_app/guidance.md`. Every `element_id` citation
  opens the cited passage together with its page image, with the passage highlighted.
  **Evidence pack (print / PDF)** prints the whole page.
- **App, Guidelines tab.** Shows the catalog: title, regulator, jurisdiction, dates, status, what
  each entry supersedes, and whether it is loaded.
- **SQL and Genie.** `prevalidation_latest` holds the findings of the newest successful job run per
  model, version and guideline. `prevalidation_runs` keeps every run, including failed runs and
  their errors. The Genie space is seeded with these tables, the grounding rules (verdicts are
  advisory and are not findings) and example questions such as "compare verdict counts across
  guidelines for a model".

The output is advisory. It is not an independent model review, effective challenge, or a
compliance determination. The model reads self-declared fields (descriptions, tags) as
assertions.

## Example: the credit PD sample, before and after documentation

The credit PD sample was pre-validated against E-23 (2027) twice. The first time, its descriptions
were empty and its notebook had one line of markdown. The second time it was documented as a full
MRM document: purpose, materiality, data, methodology, testing, limitations, explainability and
monitoring, with the governed tags set. The evidence was otherwise the same.

| Verdicts | Thin documentation | Full documentation |
|---|---|---|
| `ready` | 0 | 21 |
| `strengthen` | 16 | 29 |
| `missing` | 36 | 4 |
| `deferred` | 5 | 10 |
| `not_applicable` | 1 | 2 |

Every requirement in both runs kept a valid citation. The other three samples are deliberately
left thin, so the contrast stays visible in the app. An on-demand run of the claims severity
sample against US SR 26-2 finished in about 45 seconds over 4 domains, with all 27 requirements
cited.

## Genie Code skills

`genie-code/` contains two skills that model developers can add to Genie Code (see
`genie-code/README.md`):

- **`mrm-notebook-scaffold`** lists the loaded guidelines and confirms one with the developer. It
  then reads the guideline section by section and writes an MRM documentation notebook, with each
  section cited by `element_id`. The scaffolded code logs exactly what the harvester, the rule
  pack and the agent read.
- **`mrm-model-gaps`** reads one model's rule findings, pre-validation verdicts and documentation,
  and proposes the concrete change (a description, a tag or a logging call) that closes each one.

Both are plain markdown, so an institution can edit them to fit its own documentation standards.

## Extending

- **Another guideline.** Load its PDF and pass its `guideline_name`. The domains and verdicts are
  guideline-agnostic.
- **More documentation.** Add a reader to `collect_documentation`, for example model cards from a
  volume, and the agent sees it on the next run.
- **From verdict to rule.** When pre-validation keeps reporting the same `missing` requirement
  across models, and the evidence for it can be harvested, write a rule for it. You can also run
  the propose-rules job on that section.

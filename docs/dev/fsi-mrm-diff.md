# Feature diff: fsi-mrm vs this accelerator

## 1. Purpose

fsi-mrm is the internal Databricks field MRM prototype. It is a per-model MRM documentation
app with a regime-agnostic, agentic pre-validation against a corpus of parsed supervisory
guidelines. This accelerator adopts its evidence pack, citation highlighting, guideline catalog,
on-demand pre-validation and Genie Code skill. It keeps its own estate-wide registry,
deterministic rule packs, sign-off record and bundle packaging.

This page records, capability by capability, where the two codebases stand, so this repository
can follow fsi-mrm when fsi-mrm improves. It is a development note, not customer documentation.

How to read it:

- **Status** in the matrix uses one of these values:

  | Status | Meaning |
  |---|---|
  | `parity` | Both have the capability and it works the same way |
  | `ours-ahead` | This repository goes further |
  | `theirs-ahead` | fsi-mrm goes further; this is a sync candidate |
  | `different-by-design` | Both have it, with a different approach on purpose |
  | `missing-here` | Only fsi-mrm has it |
  | `not-applicable` | The capability has no counterpart by design |

- File references are relative to each repository's root.

| | Revision compared |
|---|---|
| fsi-mrm | `ab31130` (2026-10-07) |
| This repository | branch `fsi-mrm-parity` (working tree, 2026-12-01), stacked on `rule-packs-flask-app` |

## 2. Capability matrix

### Evidence pack (per-model document)

| Capability | fsi-mrm | This repository | Status | Notes |
|---|---|---|---|---|
| Model search and browse across any UC catalog/schema | `app/routes.py` (`/api/model/search`), `app/static/app.js` (`renderBrowse`, `doSearch`) | Overview lists the **registry inventory** (`apps/mrm/mrm_app/services.py` `overview`) | `different-by-design` | We show only models discovered in scope by the refresh job. There's no ad-hoc search of models outside the scopes |
| Version picker (document any version) | `/api/model/versions`; every section takes `version` | The harvested version only (`model_documentation.model_version`) | `theirs-ahead` | Our history section lists versions but can't render an older version's pack |
| Executive summary (registered-model description) | `app/core.py`, `app/objects.py` `ModelDescription` | `model_documentation.model_description`; Model page section `summary` | `parity` | |
| Model history (versions, submitter, date, aliases) | `ModelVersions`, `ModelPreviousVersion` | `src/osfi_mrm/harvest/documentation.py` `_versions` → `versions` | `parity` | |
| Submission request (version description) | `ModelSubmission` | `version_description`; section `submission` | `parity` | |
| Developmental history (run description) | `ModelExperiment` / `ExperimentDescription` | `run_description` (`mlflow.note.content`); section `development` | `parity` | |
| Developmental overview: notebook | `Notebook`; workspace HTML export or job-run export; UI shows **markdown and PNG image outputs**, never code (`app.js` `renderNotebook`) | `documentation.py` `read_notebook` (job-run export or SOURCE export); UI shows markdown, collapsible code and **text** outputs (`app.js` `notebookHtml`) | `different-by-design` | Ours keeps text and table outputs and code. fsi-mrm keeps plot images. See gap G2 |
| Artifacts and flavors | `Artifacts`, `ArtifactFlavor` | `artifacts.flavors`, `artifacts.files`; section `artifacts` | `parity` | |
| Parameters | `ExperimentParameters` | `params`; section `parameters` | `parity` | |
| Metrics | `ExperimentMetrics` | `metrics`; section `metrics` | `parity` | |
| Signature graph | `ArtifactSignature`; client-side graph (`renderSignatures`) | `artifacts.signature`; SVG (`app.js` `signatureSvg`) | `parity` | |
| Data dependencies | `ExperimentDataSources` | `data_dependencies` (`readers.read_run` dataset inputs); section `data` | `parity` | |
| Lineage | Recursive **UC table lineage** (`core.py` `__process_lineage`), up to 3 hops, UC-style SVG | `lineage_edges` from MLflow inputs and MLmodel resources, one hop, SVG (`app.js` `lineageSvg`) | `theirs-ahead` | Ours adds asserted model-of-models edges that fsi-mrm lacks. See gap G3 |
| Per-section guidance text | `app/tmpl/verbatim.yml` (YAML: header, info, error per section) | `apps/mrm/mrm_app/guidance.md` (one markdown file, `## id \| Header`), `guidance.py` | `different-by-design` | Markdown, regime-neutral, with a test that every rendered section has guidance |
| Inventory, rule findings, monitoring, sign-off sections | — | Model page sections `inventory`, `findings`, `monitoring`, `signoff` | `ours-ahead` | |
| PDF export | Server-assembled document HTML (`/api/mrm/document`) printed through an iframe (`app.js` `exportPdf`) | Browser print of the Model page with print CSS ("Evidence pack (print / PDF)") | `different-by-design` | |
| Caching of section fetches | `app/cache.py` `ResponseCache` (60 s, per identity) | None; every read is a SQL query as the user | `different-by-design` | Registry reads are cheap. fsi-mrm calls MLflow live |

### Regulatory corpus and citations

| Capability | fsi-mrm | This repository | Status | Notes |
|---|---|---|---|---|
| Guideline PDFs shipped | `regulations/docs/` (20 PDFs, about 14 MB) | Not committed. `guidelines/pdfs/` is git-ignored; upload to the volume | `different-by-design` | See gap G5 (licensing and size) |
| Guideline catalog | `regulations/MANIFEST.md` (prose tables) plus a hard-coded `GUIDELINES` list in `app/agent.py` | `guidelines/MANIFEST.md` (one machine-readable table) → `guideline_catalog` table, `list_guidelines()` with catalog columns, app **Guidelines** tab | `ours-ahead` | Ours adds `status`, `supersedes`, effective dates and a `loaded` flag |
| Parsing with `ai_parse_document` | `regulations/Regulatory Guidance Parsing.py`; full rebuild with overwrite on every run; `descriptionElementTypes='*'` | `src/osfi_mrm/guidelines.py`, `notebooks/10_load_guidelines.py`; incremental (only new or changed PDFs); no figure descriptions | `different-by-design` | Ours is cheaper on re-runs. fsi-mrm also gets AI descriptions of figures. See gap G6 |
| Section index | Running count of `section_header`/`title` elements | Same method, with HTML tags stripped from titles | `parity` | |
| Guideline UC functions | `get_guideline_sections`, `get_guideline_section`, `get_guideline`, `list_guidelines` | `list_guidelines` (with catalog columns), `get_guideline_sections`, `get_guideline_section` | `parity` | We don't create `get_guideline` (whole document), which fsi-mrm keeps as a legacy fallback |
| Page images and bounding boxes | `imageOutputPath`; `x1..y2`, `image_uri` per element | Same columns and approach | `parity` | |
| Citation highlighting | `app/highlight.py` (Pillow), `/api/mrm/citation`, citation drawer (`openCitationDrawer`) | `apps/mrm/mrm_app/citations.py`, `/api/guidelines/citation` and `/api/guidelines/element`, citation drawer (`openCitation`) | `parity` | Ours reads the image through the Files API as the user, and accepts only `/Volumes/` paths |

### Agentic pre-validation

| Capability | fsi-mrm | This repository | Status | Notes |
|---|---|---|---|---|
| Planner (TOC → domains, fairness judgment) | `app/orchestrator/routing.py`, `domains.py` | `apps/mrm/mrm_agent/engine.py` `plan`, `domains.py` | `parity` | Same six domains and fairness borrowing |
| Domain specialists | LangGraph map-reduce (`graph.py`, `nodes.py`), async, semaphore, **tool loop** over `get_guideline_section` | Thread pool, sections **fetched up front**, no tool loop | `different-by-design` | Ours is bounded and deterministic in its calls. fsi-mrm lets each specialist choose what to read |
| Max sections per domain | 14 (`state.py`) | 8 (`engine.py`) | `different-by-design` | |
| Editor (scope, point of view, confidence) | `nodes.py` `_editor` (sections A, B, E markdown) | `engine.py` editor call (JSON `scope`, `pov`, `confidence`) | `parity` | |
| Verdicts | `ready`, `strengthen`, `missing`, `over`, `deferred`, `na`, with icon markers | `ready`, `strengthen`, `missing`, `over_indexed`, `deferred`, `not_applicable` | `different-by-design` | Ids differ. Map `over` ↔ `over_indexed` and `na` ↔ `not_applicable` when porting |
| Output format | Markdown coverage-table rows and finding strings | Structured requirement rows (`domain`, `section_id`, `anchor`, `verdict`, `evidence`, `next_step`, `element_ids`, `cited`) | `ours-ahead` | Ours can be stored, queried and grounded |
| Citation grounding | `element_id N` literal required by the prompt; not validated | `element_ids` filtered to the assigned section's ids; requirements with an unknown section or verdict are dropped; `cited=false` is flagged | `ours-ahead` | |
| LLM retries | Jittered backoff on 429 and 5xx (`llm.py`, `max_retries=5`) | Jittered backoff on 429 and 5xx (`mrm_agent/retry.py`, `max_retries=5`), used by the app and the job | `parity` | G1 closed |
| Live streaming to the UI | NDJSON (`events.py`): `plan`, `status`, **`trace`** (per-agent thoughts and tool reads), `result`, `heartbeat`, `report`, `done`, `error`; per-agent drawer | SSE (`apps/mrm/mrm_app/prevalidate.py`): `start`, `plan`, `domain_started`, `domain_finished`, `summarizing`, `finished`, `result` or `error`; keep-alive comments; agent chips | `theirs-ahead` | We have no `trace` thought stream and no per-agent drawer. See gap G4 |
| On-demand run from the UI with guideline picker | Modal picker (`openGuidelineModal`) grouped by region | Picker on the Model page grouped by jurisdiction, superseded editions marked | `parity` | |
| Persisted results | None (streamed only) | Job `mrm_prevalidate` → `prevalidation_runs`, `prevalidation_findings`, `prevalidation_latest` | `ours-ahead` | On-demand runs in our app are not persisted |
| Submission | Live MLflow and UC reads, pruned (`agent.py` `_prune_for_context`) | Registry rows plus `model_documentation` (`mrm_agent/submission.py`) | `different-by-design` | Ours makes the app and the job see the same submission |
| Model endpoint | Base Claude endpoint, OpenAI-compatible client (`llm.py`) | `w.serving_endpoints.query` as the user (app) or job identity | `different-by-design` | |

### Deterministic layer, governance and operations

| Capability | fsi-mrm | This repository | Status | Notes |
|---|---|---|---|---|
| Estate discovery and harvest (scopes, tags, prune) | — | `src/osfi_mrm/discovery`, `harvest`, `refresh.py` | `ours-ahead` | |
| Deterministic rules (rule packs, DSL, evidence vocabulary) | — | `src/osfi_mrm/rules/`, `packs/osfi_e23.yaml` | `ours-ahead` | |
| Agent-to-rule path | — | `rules/candidates.py`, `notebooks/09_propose_rules.py` | `ours-ahead` | |
| Monitoring evidence (monitors, GenAI evals) | — | `harvest/harvest.py` `_liveness`, `monitoring_snapshots` | `ours-ahead` | |
| Sign-off record | — | `signoff_decisions`, `signoff_status`, Sign-off tab | `ours-ahead` | |
| Genie space | — | `src/osfi_mrm/registry/genie.py` (13 tables, instructions, example SQL, joins, snippets, benchmarks) | `ours-ahead` | |
| Genie Code skills | `regulations/skills/mrm-notebook-scaffold` | `genie-code/skills/mrm-notebook-scaffold`, `genie-code/skills/mrm-model-gaps` | `ours-ahead` | Ours adds the gaps skill and the harvester tag contract |
| Example model | Credit adjudication on a public credit dataset (hyperopt XGBoost vs KNN, WoE), partner co-developed (`examples/credit_adjudication`) | Synthetic, fully documented credit PD (`notebooks/01_sample_credit_pd.py`, `samples/credit_pd`) plus three deliberately thin samples | `different-by-design` | Ours is synthetic and citable to E-23 |
| Governed tags | `model_materiality`, `model_review` (registered model); `model_type`, `model_selection`, `model_complexity`, `model_explainability` (version) | `mrm_materiality`, `mrm_complexity`, `mrm_review_status`, with fsi-mrm names as fallbacks (`harvest/harvest.py` `GOVERNED_TAGS`) | `different-by-design` | We don't harvest `model_selection` or `model_explainability` on purpose; that belongs in documentation |
| Auth | Single app identity: PAT or OAuth M2M (`app/auth.py`); the forwarded user is only logged | On behalf of the user only (`apps/mrm/mrm_app/auth.py`); scopes `sql`, `dashboards.genie`, `serving.serving-endpoints`, `files.files` | `different-by-design` | |
| Config | Committed `mrm.conf` (INI) | Bundle variables and app environment variables | `different-by-design` | |
| Packaging and deploy | `app.yaml` and manually run notebooks | Asset bundle (`databricks.yml`, `resources/*.yml`), install job | `ours-ahead` | |
| Tests | None | About 370 tests (`tests/`), including bundle-contract and public-safety tests | `ours-ahead` | |
| CI and dependency updates | `.github/dependabot.yml` | No `.github` | `missing-here` | See gap G7 |
| REST API and Swagger | flask-restx, one endpoint per document section, Swagger at `/swagger` | flask-restx, aggregate endpoints, Swagger at `/swagger` | `different-by-design` | |
| Debug flow tracing (`log_level = DEBUG`) | `app/__init__.py`, `nodes.py` timing logs | Standard logging (`MRM_LOG_LEVEL`) | `theirs-ahead` | Minor |
| Reference architecture modal | `app/static/reference_architecture.svg` | `docs/images/architecture.png` (docs only) | `not-applicable` | |

**Status counts:** parity 16 · ours-ahead 14 · theirs-ahead 5 · different-by-design 17 ·
missing-here 1 · not-applicable 1 (54 rows).

## 3. Behavioural differences that matter

| Area | fsi-mrm | This repository | Impact when porting |
|---|---|---|---|
| Specialist reading | Tool loop: the model calls `get_guideline_section` up to `specialist_max_tool_iters` (12) times, restricted to assigned sections | Sections prefetched once and given in the prompt | Prompt changes in fsi-mrm about how to use the tool don't apply here. Port only the assessment contract |
| Verdict ids and markers | `over`, `na`; Bootstrap-icon markers in the text | `over_indexed`, `not_applicable`; no markers (the UI styles by id) | Translate ids. Don't copy the markers |
| Result contract | Markdown rows and strings, which the UI parses | Strict JSON per requirement, validated in `engine._assess` | New fields in fsi-mrm need a column in `prevalidation_findings` and the app table |
| Citation contract | The `element_id N` literal in prose, linkified in the UI | Integer list, checked against the section's ids | Already stricter |
| Submission source | Live MLflow and UC calls per request, cached for 60 s | Harvested `model_documentation`, so data is as fresh as the last refresh | New evidence in fsi-mrm needs a harvester field and a `submission.py` field |
| Notebook content | Markdown plus PNG outputs | Markdown, code and text or table outputs | — |
| Lineage | UC lineage API, recursive | MLflow inputs and resources | — |
| Identity | One app identity for every viewer | Each viewer's own grants (OBO) | Any fsi-mrm feature that reads through the app identity needs an OBO scope here |
| Streaming | NDJSON with a 7 s heartbeat and per-agent trace | SSE with a 10 s keep-alive; no trace | — |
| Parsing | Full overwrite each run; figure descriptions on | Incremental; figure descriptions off | — |
| Failures | Specialist failure becomes a caveat; retries on 429 and 5xx | Specialist failure becomes a caveat; retries on 429 and 5xx | — |

## 4. Keep in sync

### Upstream items to watch

| fsi-mrm path | Maps to here | What to port |
|---|---|---|
| `app/orchestrator/domains.py` | `apps/mrm/mrm_agent/domains.py` | Domain list, `matches` text, the assessment contract (deferred vs missing), fairness rules |
| `app/orchestrator/routing.py` | `apps/mrm/mrm_agent/engine.py` `plan` | Planner prompt and borrowing rules |
| `app/orchestrator/nodes.py`, `llm.py` | `engine.py` `_assess`, editor | Editor prompt, salvage logic, retry policy |
| `app/orchestrator/events.py`, `bridge.py` | `apps/mrm/mrm_app/prevalidate.py`, `static/app.js` `runPrevalidation` | New event types (for example `trace`) |
| `app/core.py`, `app/objects.py` | `src/osfi_mrm/harvest/documentation.py`, `app.js` `model` | New evidence-pack sections or fields |
| `app/tmpl/verbatim.yml` | `apps/mrm/mrm_app/guidance.md` | Guidance wording (rewrite it, regime-neutral) |
| `app/highlight.py` | `apps/mrm/mrm_app/citations.py` | Box styling, multi-element highlights |
| `regulations/Regulatory Guidance Parsing.py` | `src/osfi_mrm/guidelines.py`, `notebooks/10_load_guidelines.py` | Parser options, section rules, new functions |
| `regulations/MANIFEST.md`, `app/agent.py` `GUIDELINES` | `guidelines/MANIFEST.md` | New or superseded guidelines (add rows, keep keys identical) |
| `regulations/skills/` | `genie-code/skills/` | Skill wording and new skills |
| `examples/` | `notebooks/01_sample_credit_pd.py`, `samples/credit_pd` | Documentation structure only (no partner content) |

### Repeatable procedure (for an engineer or a coding agent)

1. **Get both revisions.** Clone or pull fsi-mrm into a scratch directory outside this repo, and
   run `git log -1 --format='%h %ad' --date=short`. Note this repo's branch and short SHA.
2. **List what changed upstream.** Run `git diff --stat <last compared SHA>..HEAD` in fsi-mrm. The
   last compared SHA is in the changelog below. Read every changed file under `app/`,
   `regulations/` and `examples/`.
3. **Walk the matrix.** For each row in section 2, open the referenced files in **both** repos and
   confirm the status:
   - **Evidence pack:** compare the section lists, fsi-mrm's `verbatim.yml` keys against our
     `guidance.md` ids, and the fields fsi-mrm's `objects.py` exposes against our
     `documentation.py` `COLUMNS`.
   - **Corpus:** compare parser options and section SQL, the function names and columns, and the
     catalog entries (every fsi-mrm guideline key should have a `guidelines/MANIFEST.md` row).
   - **Agent:** compare domains, verdict ids, prompts, `max_sections_per_domain`, retry policy and
     event types.
   - **Skills and example:** compare file lists and section outlines.
   - Add a row for any capability that's new on either side.
4. **Update statuses** and the counts line. Move any row that becomes `theirs-ahead` or
   `missing-here` into section 5 with a size.
5. **Port, or record a decision.** Port small items. For anything left `different-by-design`,
   state the reason in Notes.
6. **Check safety.** Run `uv run pytest -q tests/test_public_safety.py`. This file must name no
   people, hosts, internal catalogs or the internal repository URL, and cite SHAs in short form
   only.
7. **Log it.** Add a dated entry to the changelog with both revisions and a one-line summary.

### Changelog

- 2026-12-01: First diff. fsi-mrm `ab31130` against `fsi-mrm-parity` (stacked on
  `rule-packs-flask-app`). Added the evidence pack, guidance, citation highlighting, guideline
  catalog, on-demand pre-validation, Genie Code skills and a documented E-23 example. 5
  `theirs-ahead` and 1 `missing-here` remain (section 5).

## 5. Gaps and backlog

| Id | Item | From row | Size |
|---|---|---|---|
| G1 | ~~Add jittered retries on 429 and 5xx to model calls~~ Done in this branch (`mrm_agent/retry.py`); the propose-rules notebook still calls without retries | LLM retries | S |
| G2 | Harvest image outputs (PNG plots) from job-run exports into `model_documentation.notebook` and render them; consider a size cap or volume storage | Notebook | M |
| G3 | Add recursive UC table lineage (lineage API, up to 3 hops) alongside the MLflow edges | Lineage | M |
| G4 | Stream per-agent `trace` events and add the per-agent drawer (needs a hook inside `_assess`) | Live streaming | M |
| G5 | Decide whether to ship guideline PDFs (licensing per regulator, about 14 MB) or a download helper for entries with direct PDF URLs | Guideline PDFs | S (decision) / M (helper) |
| G6 | Optional figure descriptions (`descriptionElementTypes`) behind a flag in the loader | Parsing | S |
| G7 | Restore dependency updates (Dependabot for pip and npm-free app) and a CI test workflow | CI | S |
| G8 | Version picker: render the evidence pack for a non-harvested version (harvest all versions, or a live read) | Version picker | M |
| G9 | Optional debug flow tracing of planner and specialist timings | Debug tracing | S |

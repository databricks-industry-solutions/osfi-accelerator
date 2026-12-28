# Frameworks and controls

The accelerator holds model evidence per universal **control**, and reports that evidence against
any number of **frameworks**: OSFI E-23, another regulator's guidance, or your own MRM policy. The
harvest, the rules and the attestations don't change when you add a framework. A framework is
data: a YAML map from its requirements to control ids.

```
harvested evidence ──► rule packs ──► gap_findings ─┐   (each rule names its controls)
                       (rule_catalog.controls)       ├─► control_status (per model × control)
people ──────────────► control_attestations ─────────┘            │
                                                                   ▼
frameworks volume ───► framework_requirements ───────────► framework_status (per model × requirement)
  maps/<guideline>.yaml
```

Evidence is collected once per model and control. A new framework reuses all of it: the only new
work is reviewing its map, and attesting any documentary control no earlier framework needed.

## Contracts

Both contracts are versioned (`@1`). A breaking change bumps the version. Both are enforced in
code by `osfi_mrm.frameworks.contract`, and every map, whether written by a person or the parse
agent, passes `validate_framework` before it is loaded.

### Control catalog: `osfi-mrm/controls@1`

[`src/osfi_mrm/frameworks/controls.yaml`](../src/osfi_mrm/frameworks/controls.yaml) is the
catalog.

| Field | Rule |
|---|---|
| `id` | `<domain>.<name>`. Stable: never renamed or reused. Retire one with `deprecated: true`. |
| `domain` | `governance`, `data`, `development`, `testing`, `validation` or `fairness`: the same six domain ids as the fsi-mrm accelerator's review domains. |
| `stage` | When the evidence can first exist: `development`, `validation`, `production`. A development-time review treats later stages as deferred, not missing. |
| `title`, `description` | The description states what evidence satisfies the control, in regulation-neutral terms. The parse agent maps requirements against it. |

A control is **automated** when an active rule names it. Each rule in a rule pack lists the
controls it evidences (`controls:` in `src/osfi_mrm/rules/packs/*.yaml`, written to
`rule_catalog.controls`). That is the bridge: an E-23 rule that checks for a monitoring snapshot
names `testing.monitoring`, so every framework requirement mapped to `testing.monitoring` shows
the result. A rule that doesn't fire means the evidence exists, not that the control is effective.

Eleven controls are automated by the `osfi_e23` pack today:

| Control | Rules |
|---|---|
| `governance.inventory` | `e23.inventory.registration` |
| `governance.ownership` | `e23.inventory.owner` |
| `governance.classification` | `e23.risk_rating.model_type` |
| `governance.decommission` | `e23.decommission.still_served` |
| `data.lineage` | `e23.data.lineage` |
| `development.documentation` | `e23.development.documentation` |
| `testing.genai_evaluation` | `e23.development.genai_eval` |
| `testing.monitoring` | `e23.monitoring.snapshots`, `.breach`, `.thresholds`, `e23.deployment.inference_logging` |
| `validation.approval` | `e23.deployment.champion_alias` (and the proposed `e23.approval.*` rules) |
| `validation.change_control` | `e23.deployment.change_control`, `.job_failed`, `.broad_access`, `.security_attestation`, `.inference_logging`, `.guardrails` |
| `fairness.human_oversight` | `e23.monitoring.contingency`, `e23.deployment.guardrails` |

The other 15 are documentary. A reviewer attests them per model (see
[Attesting a documentary control](#attesting-a-documentary-control)).

### Framework map: `osfi-mrm/framework@1`

One file per framework, named `<framework_id>.yaml`.

```yaml
contract: osfi-mrm/framework@1
framework_id: CA_OSFI_E-23_Model-Risk-Management_2027   # the guideline key (MANIFEST.md)
title: Guideline E-23 — Model Risk Management
issuer: OSFI                    # optional
jurisdiction: Canada            # optional
version: "2027"                 # optional
effective_date: "2027-05-01"    # optional
source:                         # a document filename, a url, or both
  document: CA_OSFI_E-23_Model-Risk-Management_2027.pdf
  url: https://www.osfi-bsif.gc.ca/...
review: approved                # draft | approved; a person sets approved
reviewed_by: Model risk committee   # required when approved
reviewed_at: "2026-12-05"       # required when approved (YYYY-MM-DD)
generated_by: human             # human | agent:<serving endpoint>
requirements:
  - id: Principle 3.2           # the unit's printed anchor (see below); unique in the file
    title: Model data
    quote: "Principle 3.2: Data used to develop the model should be suitable for the intended use."
    page: 14                    # optional; 1-based physical PDF page, not the printed folio
    controls: [data.quality, data.lineage, fairness.bias]   # 0-10 catalog ids; [] = unmapped
    rationale: Data must be accurate, representative, traceable and checked for bias.
```

Unknown fields are rejected, so typos fail at load time instead of being silently ignored.
`framework_id` is the guideline key from [`guidelines/MANIFEST.md`](../guidelines/MANIFEST.md), the
same key the rule packs, the pre-validation results and the parsed corpus use.

**One requirement per unit.** A requirement is the most specific numbered unit of the document
(principle, article, section, paragraph). Where the text is not numbered, it is the most specific
heading that sets an expectation. A unit is never split into several requirements, so maps of
different documents have comparable granularity.

**Anchors use only printed text.** A numbered unit's `id` is its number as printed
(`Principle 2.1`, `Article 9`, `4.3`, `VI`). An unnumbered unit's `id` is its heading exactly as
printed (`Conceptual Soundness`, `Model rationale`), with no number. If the same heading text
appears under two sections, the two units share an id and are merged; give them distinct ids by
hand in that case.

**Quotes are verbatim.** One contiguous span of one or two consecutive sentences, at most 400
characters, that best states the unit's expectation.

### Requirement status

`control_status` gives one row per model and control:

| `state` | Meaning |
|---|---|
| `gap` | An active rule naming the control fired for this model (`failing_rules`), or the latest valid attestation is `not_met`. |
| `evidenced` | Rules name the control and none fired, or a reviewer attested `met` (with an evidence link) or `not_applicable`. |
| `pending` | No rule names the control and nobody has attested it: documentary evidence not yet assessed. |

`framework_status` rolls that up per model and requirement:

| `status` | Meaning |
|---|---|
| `gap` | A mapped control is in gap. `max_severity`, `failing_controls` and `failing_rules` say which. |
| `pending` | No mapped control is in gap, but one awaits attestation (`pending_controls`). |
| `evidenced` | Every mapped control is evidenced. `automated_controls` and `attested_controls` say how. |
| `unmapped` | No control maps to the requirement, so the registry holds no evidence for it. |

A requirement is never `evidenced` while one of its controls is unassessed. Severity comes from
the rule (for example, missing monitoring is `high` for a served model and `warn` for a registered
one). It doesn't vary by framework.

`control_status_history` keeps a snapshot of `control_status` from every framework load (each
refresh), so "what was this model's status on 1 March?" has an answer. The maps themselves are
versioned in Git.

### Attesting a documentary control

On a model's page in the app, **Controls and attestations** lists every control with its state and
evidence. **Attest** records one row in `control_attestations`. The app checks it as the signed-in
user and writes it with its service principal, with `attested_by` = the user from the app proxy
(`identity_source = 'app_proxy_header'`), as for sign-off decisions
([signoff.md](signoff.md#who-can-write-the-decision-tables)):

- `status`: `met` (needs an evidence link: a `/Volumes/` path or an `https://` URL), `not_met`, or
  `not_applicable`;
- a note saying what was reviewed and the conclusion;
- optionally a `valid_until` date (an expired attestation stops counting, and the control returns
  to `pending`) and **This version only** (a new model version returns it to `pending`).
- **All models** for an institution-wide control, such as `governance.framework` (the MRM policy)
  or `governance.roles`: one row with `model_key = '*'` counts for every model, and a later
  model-specific attestation overrides it for that model (whichever is later counts).

The model owner and developer cannot attest their own model. The table is append-only, and the
latest valid row per model and control counts. One attestation answers every framework that maps a
requirement to that control. The API is `POST /api/frameworks/attestations`.

## Storage

Maps live in the `frameworks` volume in the registry schema:

```
/Volumes/<catalog>/<registry_schema>/frameworks/
  maps/      <framework_id>.yaml, one per framework
  notes/     <framework_id>.txt, what the parse agent's checks changed or rejected
```

Source documents are the guideline corpus: PDFs in the `guidelines` volume, parsed into
`guideline_elements` by **OSFI MRM - load guidelines (optional)**.

- **Setup** (`mrm_setup`) creates the volume and copies the repo's [`frameworks/`](../frameworks)
  folder into `maps/`, overwriting files with the same name. Maps committed to the repo are the
  maintained ones. To customize a seeded map, give the copy a new `framework_id` or edit it in your
  fork.
- **Refresh** (`mrm_refresh`) reloads every map into `controls` and `framework_requirements`
  (`notebooks/13_load_frameworks.py`, after the rules run) and snapshots `control_status`. One
  invalid map fails the load, and the error lists every problem, so a bad map never half-loads.

## Adding a framework

**From a document (agent):**

1. Add a row to [`guidelines/MANIFEST.md`](../guidelines/MANIFEST.md) and put the PDF, named
   `<guideline>.pdf`, in the `guidelines` volume's `raw/` folder. Run
   `databricks bundle run mrm_load_guidelines`. The guideline key is the framework id.
2. Run `databricks bundle run mrm_frameworks_parse`. For each guideline in the corpus without a
   map (or the ones named in the `guidelines` parameter), the job reads the parsed text, asks
   `llm_endpoint` for requirements mapped to the catalog, takes the title, issuer, jurisdiction
   and effective date from the catalog, and writes `maps/<guideline>.yaml` with `review: draft`.
   It then reloads the tables.
3. Review the draft: check the anchors, the mappings and anything that is unmapped. Then set
   `review: approved` with `reviewed_by` and `reviewed_at`, and commit the map to your fork's
   `frameworks/` folder so setup re-seeds it.
4. Attest, per model, any documentary control the new map uses that no earlier framework needed.
   The Frameworks tab lists what is pending.

The agent makes two judgments: what the requirements are, and which controls they map to.
Everything else is checked in code (`osfi_mrm.frameworks.parse.ground`). A requirement whose quote
isn't on the cited page verbatim is rejected. Unknown control ids are dropped. Requirement ids are
de-duplicated across chunks. The job prints every rejection.

**By hand:** write a map to the contract above, put it in `maps/` (or `frameworks/` in your fork),
and run the refresh.

## The idempotent parse agent

Parsing is idempotent, and the same engine (`osfi_mrm.frameworks.idempotent`) runs in two places
that share one Lakebase Autoscaling ledger (`resources/ledger.yml`, suspends after 5 idle minutes).
The ledger is optional and not deployed by default: add `resources/ledger.yml` to `include` in
`databricks.yml` and set `framework_ledger` ([configuration.md](configuration.md)).


- **The parse job** (`mrm_frameworks_parse`) for batch work. It uses the ledger when the
  `framework_ledger` bundle variable is set and runs on serverless job compute.
- **The parse agent** (`agents/framework-parser`), an Agent Bricks Runtime app
  (`databricks-agentbricks` 0.11.0, `DurableAgentServer`, Beta), for interactive and
  agent-to-agent callers. Databricks Apps accept OAuth tokens only (a CLI profile, another app,
  a service principal), not the tokens workspace notebooks and jobs use, which is why the job
  runs the engine itself instead of calling the app.

Both compute the same content key, so a document either has parsed is served to the other. The
key includes which controls are automated (the caller sends the ids; the agent checks them), so
a rule that starts evidencing a new control yields new drafts that mark it.

```bash
# after adding resources/ledger.yml to include in databricks.yml:
databricks bundle deploy --var catalog=<catalog> --var framework_ledger=osfi-mrm-ledger-dev
databricks bundle run mrm_frameworks_parse --var catalog=<catalog> --var framework_ledger=osfi-mrm-ledger-dev
uv tool install databricks-agentbricks==0.11.0
scripts/deploy_framework_agent.sh <profile> <target> <llm_endpoint>
uv run python scripts/idempotency_demo.py --profile <profile> --warehouse <id> \
  --catalog <catalog> --guideline <guideline key in the parsed corpus> --model <llm_endpoint>
```

**Why it must be idempotent.** LLM output varies even at temperature 0: two parses of the same
regulation return different requirement sets. Jobs retry, requests repeat, and the runtime replays
a crashed run at least once. Without idempotency, any of those would silently change a framework
map, and with it every model's status. The parse is idempotent at four levels:

| Level | Mechanism |
|---|---|
| Transport | The agent's invocation `id` is a UUID derived from the content key, so the runtime returns the stored invocation for a repeat. A failed invocation stays failed under its id, so retry *n* uses the id derived from (key, *n*): retries stay deterministic too. |
| Result | `parse_results` stores one map per content key (a hash of document, catalog, prompt, schema, model, chunk size, contract and engine version), first writer wins. Bumping `ENGINE_VERSION` after a grounding change rebuilds maps from the stored model answers, with no model calls. |
| Model call | `model_calls` stores every model response before use, so a recovered or retried run resumes with the same answers. |
| Contract | Only a valid map is stored; a failed chunk fails the attempt instead of caching a partial map. |

The only way to get a new map is to change an input, which changes the key. `parse_attempts`
audits every attempt (`GET /api/ledger/<content_key>` on the app). `scripts/idempotency_demo.py`
demonstrates each level against a real regulation.

**Cost.** Databricks Apps cannot scale to zero yet, so the agent is an always-on app. Stop it
between uses with `agentbricks deployments stop agent-bricks-osfi-fw-parser`. The ledger compute
and the job's serverless compute scale to zero on their own. The agent app is created by the
Agent Bricks CLI, not the bundle, so `bundle destroy` does not remove it: delete it with
`agentbricks deployments delete agent-bricks-osfi-fw-parser`. The ledger project is purged with
the bundle (`purge_on_delete: true`); it only memoizes parses, so losing it costs a re-parse.

## Relationship to fsi-mrm

fsi-mrm reviews one model's *documentation* against a regulation's text with an LLM supervisor.
This accelerator checks *platform evidence* for every model against deterministic rules. The two
contracts are designed to be shared:

- the control `domain` ids are fsi-mrm's six review domains;
- `stage` carries fsi-mrm's "deferred to a later lifecycle stage" distinction;
- framework ids are fsi-mrm's `<REGION>_<BODY>_<DOC>_<YEAR>` corpus file names (without `.pdf`);
- a requirement's verbatim `quote` and `page` can be found again in any parse of the same PDF,
  including fsi-mrm's `reg_entities`, without sharing element ids.

Documentary controls (no rule names them) are where an fsi-mrm-style document review would plug
in: its verdicts could pre-fill attestations for a reviewer to confirm.

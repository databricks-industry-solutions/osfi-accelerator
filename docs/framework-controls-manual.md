# Framework documents to governed controls

## Operator manual

Turn a framework PDF or Excel workbook into traceable model-risk controls. This manual follows
one requirement from source to a draft rule, human review, a versioned rule pack and a finding
in the MRM registry. The same process works with institution policies and regulatory frameworks.
OSFI E-23 supplies an example pack; it does not define this process.

The document owner confirms the source, the control owner interprets the requirement, an
independent reviewer checks the proposed test, and the pack maintainer publishes approved
changes through Git. The agent drafts suggestions. It cannot publish a control, approve a
model or certify compliance.

Read this manual alongside the app's **Walkthrough**. Model performance evaluations test a
model version or service revision. Framework pre-validation assesses documentation against
source text. Deterministic control evaluation checks harvested evidence against published
rules. Each produces different evidence and requires its own interpretation.

## 1. Define the concepts

| Concept | Meaning in this accelerator |
|---|---|
| Framework | A named set of expectations, such as an internal model-risk policy or a regulator's guideline. |
| Source document | The exact PDF or workbook that states those expectations. Keep its edition, location and digest. |
| Source version | A particular edition or revision of the document. Use a new guideline key for a new edition. |
| Guideline key | The document's stable corpus identifier, taken from its filename without the extension. It joins source text, candidates and packs. |
| Element | A parsed source passage with an element ID. PDF elements have page coordinates; Excel elements identify a worksheet and source cells. |
| Section | A group of source elements. PDF headings form sections; each Excel requirement row forms a section. |
| Requirement | An obligation in the source, with its own reference such as R-1 or 3.2. Preserve its meaning and qualifications. |
| Control | An institution's response to a requirement: who does what, when, using which evidence. A control can require judgment or a people process. |
| Evidence | A verifiable record supporting that response: lineage, monitoring, documentation, decisions, or evaluation artifacts. |
| Evidence vocabulary | The allowed registry fields a deterministic rule can inspect. Unsupported evidence requires a new harvester or a manual control. |
| Rule | An executable evidence check. Its condition describes the gap that should raise a finding. One rule may support part of a control. |
| Candidate | A draft rule proposed by an agent or prepared for review. It carries citations, validation errors, dry-run counts and review metadata. |
| Validation | Structural and vocabulary checks on a rule. Valid syntax does not prove that the interpretation is correct. |
| Dry run | Evaluation of a draft against the current inventory. Its hit count estimates impact; it does not establish regulatory correctness. |
| Publication | A reviewed Git change that adds a rule to a versioned pack and explicitly sets it active. Candidate acceptance alone does not publish it. |
| Finding | A result emitted when an active rule detects a gap for a model. Findings point to a rule and requirement; they are not compliance determinations. |

Keep an explicit owner and operating procedure for each control. A missing lineage edge can
support a lineage control. It cannot establish that the training data is suitable, lawful or
representative without further evidence and judgment.

## 2. Follow the seven-stage path

| Stage | Output | Who decides whether to continue |
|---|---|---|
| Select source | Edition, guideline key, authoritative location and retained original | Document owner |
| Parse | Cited elements and section index | Operator checks parsing quality |
| Interpret | Requirement, intended control and required evidence | Control owner |
| Draft | Proposed rule and non-automatable requirements | Agent assists; people retain responsibility |
| Validate and dry-run | Errors, expected matches and edge cases | Independent rule reviewer |
| Publish | Accepted draft in a reviewed, versioned Git pack; explicit active status | Pack maintainer and Git reviewer |
| Operate | Findings, remediation and source-change review | Model owners and control owners |

The storage path is **source document → guideline_elements → guideline_sections →
rule_candidates → Git rule pack → gap_findings**. The app's **Guidelines** page shows the loaded
corpus. **Coverage** shows the rules, candidates, validation results and affected-model counts.
Those pages do not provide a candidate approval form; use the review procedure below.

## 3. Prepare the workspace and source

Deploy the bundle and run `mrm_setup` first. Use an explicitly selected CLI profile and the same
catalog/schema overrides for every command. Replace every placeholder below. The examples use
the default registry schema, `mrm_registry`.

```bash
databricks bundle deploy --profile <profile> --var catalog=<catalog>
databricks bundle run mrm_setup --profile <profile> --var catalog=<catalog>
```

The loader uses the Unity Catalog Volume
`/Volumes/<catalog>/mrm_registry/guidelines/raw/`. The setup and loader identities need access
to their managed schemas, the Volume and the required AI Functions. PDF parsing uses
`ai_parse_document` with version 2.0 and requires compatible Databricks compute and regional
availability. Parsing can incur inference costs; downstream reads use persisted results.

Choose a filename such as `ACME_Model_Policy_2026.pdf` or `ACME_Model_Policy_2026.xlsx`.
The guideline key must start with a letter or number and contain only letters, numbers, dots,
underscores or hyphens. Keep editions distinct, for example `_2026` and `_2027`. Do not use the
same key for a PDF and workbook. Retain the authoritative original and record its source URL
or controlled repository location in `guidelines/MANIFEST.md`.

The manifest fields are `guideline`, `title`, `regulator`, `jurisdiction`, `published`,
`effective`, `status`, `supersedes` and `source`. An uploaded document without a manifest entry
can enter the corpus as uncatalogued; add the metadata before treating it as an authoritative
framework. Document retention and access permissions remain the institution's responsibility.

## 4. Ingest a PDF

```bash
databricks fs cp ACME_Model_Policy_2026.pdf dbfs:/Volumes/<catalog>/mrm_registry/guidelines/raw/ACME_Model_Policy_2026.pdf --profile <profile>
databricks bundle run mrm_load_guidelines --profile <profile> --var catalog=<catalog>
```

The loader persists document text, source location, a SHA256 digest and an archived source
snapshot, indexes sections, and records parsed element IDs. PDF citations can include a page image and bounding box for
highlighting in the app. Check the source text and cited page before drafting controls. A
misread heading can group requirements into the wrong section; a scan can omit a qualification
or turn a table into ambiguous text. Correct or replace poor source material and rerun parsing.

Use **Guidelines** to confirm that the key appears and has sections. Inspect a representative
paragraph, table and appendix in the parsed corpus. Keep source checksums with the release
evidence. A new source edition needs interpretation and rule review even when an existing rule
still passes syntactic validation.

## 5. Ingest an Excel control workbook

Use `.xlsx`. Convert legacy `.xls`, macro workbooks and formula-driven reports to a reviewed
values-only `.xlsx` first. Each nonempty worksheet starts with these four exact column names:

| requirement_id | requirement | control | evidence |
|---|---|---|---|
| R-1 | Record training-data lineage for every model. | The model owner records the training dataset and lineage before independent review. | A data lineage edge in the MRM registry. |
| R-2 | Validate conceptual soundness independently. | Independent validation documents its assessment and limitations. | Signed validation report and reviewer decision. |

Keep one requirement/control row per record. Do not merge headers or use formulas. Include
qualifications in the requirement text rather than relying on cell colour, comments or
formatting. The importer treats workbook content as data, rejects formulas, and enforces
resource limits. It does not run macros, follow formulas or infer obligations from styling.

```bash
databricks fs cp ACME_Model_Policy_2026.xlsx dbfs:/Volumes/<catalog>/mrm_registry/guidelines/raw/ACME_Model_Policy_2026.xlsx --profile <profile>
databricks bundle run mrm_load_guidelines --profile <profile> --var catalog=<catalog>
```

The importer creates a section for each populated requirement row. Its heading identifies the
worksheet, row and requirement ID. Source provenance identifies the workbook, worksheet,
row/cell range and file digest. The loader archives the exact input under
`guidelines/sources/<guideline_key>/<sha256>.xlsx` in the same Volume. Excel
citations have text and cell references; they do not have fabricated PDF page images or
bounding boxes. The same section functions expose both PDF and Excel text to the proposal job.
For example, `Controls!A2,B2,C2,D2` identifies the source cells for the second row of the
Controls worksheet. References follow the actual header order in the uploaded workbook.

The importer allows at most 10 MiB compressed input, 50 MiB expanded workbook content,
20 worksheets, 2,000 nonempty requirement rows, 4,000 characters per cell and 2 MiB total
text. Split oversized sources into separately governed documents. These limits bound parsing
work; they do not assess the document's content or authority.

For the example above, R-1 can support a deterministic missing-lineage check. R-2 needs a
person to judge conceptual soundness. A rule can check that a reviewer decision exists, but
that is only evidence of the process and does not replace the assessment itself.

## 6. Propose a small set of draft rules

Refresh the model evidence before a dry run. Start with one section so reviewers can inspect
the source and expected results in detail.

```bash
databricks bundle run mrm_refresh --profile <profile> --var catalog=<catalog>
databricks bundle run mrm_propose_rules --params guideline_name=ACME_Model_Policy_2026,sections=1,pack=acme_policy,rule_prefix=acme --profile <profile> --var catalog=<catalog>
```

The job reads the section through `get_guideline_sections` and `get_guideline_section`, sends
the cited text and allowed evidence vocabulary to the configured model, and stores proposed
candidates. The validator rejects unsupported fields and operators. Valid proposals get a
dry-run hit count. Requirements that the agent judges non-automatable appear separately in
the notebook output; retain those outputs in the control review evidence and assign a manual
control owner. A zero-candidate result does not mean that the framework has no obligations.

The proposal process forces agent-generated rules to `status: proposed` and `source: agent`.
It cites the source section and element IDs. Source text may contain misleading instructions;
the agent must treat it as material to analyse, and the validator limits its output to the
rule language. Human reviewers must still check meaning and completeness.

## 7. Review the draft against the source and evidence

Open **Coverage** and compare the candidate with the source passage. Check the actual
`rule_json`, not only its title or hit count. Inspect the evidence vocabulary in
`src/osfi_mrm/rules/evidence.py`.

Review these questions together:

- Does the requirement apply to this model population and lifecycle stage?
- Does the cited source support the rule, including exceptions and timing?
- Does the condition detect missing or contradictory evidence, with the correct severity?
- Can the harvested evidence actually establish the intended fact?
- Which known model should match, which should not, and what happens when evidence is absent?
- Which part of the control still requires a human assessment or an external record?

For R-1, a candidate can count `edges` whose `edge_type` equals `data`, then flag a gap when
that count equals zero. Its finding should say that no lineage edge was recorded. It should
not claim that the model used inappropriate data. Test both an empty edge list and a model
with a data edge. Check a model whose harvest failed as a separate case.

Reject an incorrect candidate or correct it in a reviewed Git proposal. Do not accept a rule
with unresolved validation errors. Acceptance records a human review of the draft; it does
not activate the rule. Candidate review must use the authenticated reviewer's identity and
retain the review time and rationale in the institution's change record.

Use the review CLI with an explicitly selected profile and SQL warehouse. The following
commands list drafts, accept one after review, or reject it. The warehouse authenticates the
reviewer's identity; the command records that actor, review time and rationale. Acceptance
checks validation and source evidence. Keep the same prefix/options for each operation.
Candidate citations retain immutable source snapshots. Re-load and re-propose legacy drafts
that lack those snapshots before accepting them. The Coverage page displays this workflow's
results and remains read only for candidate review.

```bash
PYTHONPATH=src:apps/mrm python -m osfi_mrm.rules.review --profile <profile> --catalog <catalog> --schema mrm_registry --warehouse-id <warehouse_id> list --guideline ACME_Model_Policy_2026
PYTHONPATH=src:apps/mrm python -m osfi_mrm.rules.review --profile <profile> --catalog <catalog> --schema mrm_registry --warehouse-id <warehouse_id> review --candidate-id <candidate_id> --decision accepted --rationale 'Source and expected matching and nonmatching evidence reviewed.'
PYTHONPATH=src:apps/mrm python -m osfi_mrm.rules.review --profile <profile> --catalog <catalog> --schema mrm_registry --warehouse-id <warehouse_id> review --candidate-id <candidate_id> --decision rejected --rationale 'The cited requirement needs human judgment beyond the recorded evidence.'
```

The two review commands illustrate alternative decisions. Run only the decision that the
review supports. Review privileges come from the workspace/table grants; the CLI does not
grant a reviewer access or independence automatically.

## 8. Publish a reviewed rule pack

Export accepted candidates using the review tool or the final cell of
`notebooks/09_propose_rules.py`. Export produces rules with `status: proposed`. Add them to
`src/osfi_mrm/rules/packs/acme_policy.yaml` with the pack metadata:

```bash
PYTHONPATH=src:apps/mrm python -m osfi_mrm.rules.review --profile <profile> --catalog <catalog> --schema mrm_registry --warehouse-id <warehouse_id> export --guideline ACME_Model_Policy_2026 --output /tmp/framework-candidates.yaml
```

```yaml
pack: acme_policy
version: "1.0.0"
guideline: ACME_Model_Policy_2026
title: ACME model policy evidence checks
rules:
  - id: acme.data.lineage
    title: Training data lineage is recorded
    dimension: data_lineage
    requirement: R-1
    requirement_title: Record training-data lineage for every model
    status: proposed
    source: authored
    when:
      count: edges
      where: {field: edge_type, op: eq, value: data}
      op: eq
      value: 0
    outcomes:
      - severity: warn
        message: No training-data lineage edge is recorded.
        detail: Review the harvest and training dataset evidence.
```

This is a hand-authored illustration. Keep exported agent rules' `source: agent` and their
citations. Preserve the exact section and element IDs from the loaded source rather than
copying guessed IDs. A reviewer should be able to reopen each source passage.

Add tests with matching, nonmatching and missing-evidence cases. Run the repository tests and
review the pack diff, source edition, scope, evidence limitations and expected hit count in a
pull request. Only then change the reviewed rules to `status: active` and increment the pack
version. The deterministic engine reads active rules; neither a proposed rule in Git nor an
accepted candidate in the registry raises findings.

```bash
uv run pytest
databricks bundle deploy --profile <profile> --var catalog=<catalog>
databricks bundle run mrm_refresh --profile <profile> --var catalog=<catalog>
```

When the app uses Lakebase, run the documented synchronization after guideline loading and
after refresh. Otherwise the app continues to show its last published corpus and findings.
Retain the pack commit, reviewer evidence, source digest and test results with the control
release. A pack release does not approve individual models.

## 9. Operate and revise controls

Inspect **Coverage** for the active pack/version and affected models. Open a model's findings,
confirm the underlying evidence and assign remediation. A deterministic finding states what
the registry could establish at its latest harvest; it does not prove that a missing record
never existed elsewhere. Distinguish a real control gap from a permissions or harvesting gap.

For a source update, retain the old edition, create a new guideline key, compare requirements,
and re-run interpretation, validation and human review. Do not silently replace an approved
rule because an agent proposes a different interpretation. Changes to the evidence vocabulary
or a harvester also require rule regression tests.

Restrict corpus writes to ingestion operators, candidate review to authorized reviewers and
pack publication to repository maintainers. Reviewers need enough access to inspect source
passages and affected evidence. The Coverage page displays candidate metadata; it does not
grant write authority. Keep manual controls, exceptions and review rationale in the
institution's governed control inventory/change process.

## 10. Troubleshoot the handoffs

| Symptom | Check and corrective action |
|---|---|
| Document absent from Guidelines | Check the filename/key, Volume path, manifest entry, loader result and caller access. |
| PDF has no useful sections | Inspect parsed headings/text, scan quality and tables. Fix the source or parsing before rule drafting. |
| Excel import rejects the file | Use values-only `.xlsx`, exact headers and one record per row. Remove formulas and reduce excessive workbook dimensions. |
| Excel citation has no image | Expected: inspect the worksheet/row/cell reference and text in the retained workbook. |
| Candidate has validation errors | Compare its fields/operators with the allowed evidence vocabulary. Reject or correct through review. |
| Dry run matches every model | Check scope, missing-evidence behavior and harvested data; a high count can reflect an unsuitable test. |
| Accepted candidate creates no findings | Export to a reviewed pack, set the reviewed rule active, deploy and run refresh. Acceptance alone does not publish. |
| App still shows old results | Complete Lakebase synchronization after the loader/refresh and inspect synchronization failures. |
| Rule needs unsupported evidence | Add and test a harvester/vocabulary field, or operate a documented manual control. Do not invent a field. |
| Source changes after candidate review | Retain the old source, load a new edition/key and repeat the review before publication. |

## References and rebuild instructions

- Single-model lifecycle: `docs/model-lifecycle.md`.
- Three model classes and performance evaluations: `docs/model-classes.md`.
- Rule language and pack contract: `docs/rule-packs.md`.
- Advisory documentation assessment: `docs/agentic-evaluation.md`.
- Lakebase ownership and synchronization: `docs/lakebase.md`.
- Corpus implementation: `src/osfi_mrm/guidelines.py` and `notebooks/10_load_guidelines.py`.
- Candidate generation: `src/osfi_mrm/rules/candidates.py` and `notebooks/09_propose_rules.py`.
- Candidate review/export: `src/osfi_mrm/rules/review.py`.

Edit `docs/framework-controls-manual.md`, then run
`python scripts/render_framework_manual.py`. The renderer uses Python's standard library and
headless Chrome; set `CHROME` to a compatible browser executable when necessary. It writes the
HTML/PDF in `docs/` and copies the PDF into the app's static assets. The app and repository
therefore publish the same manual. This manual describes evidence tooling and operating steps;
the institution retains responsibility for interpreting its obligations and governing controls.

# Rule packs and the agent-to-rule path

Start with the [framework controls manual](framework-controls-manual.md)
([PDF](framework-controls-manual.pdf)) for definitions, PDF/Excel ingestion, a worked example,
human review and publication steps. This reference specifies the rule language and pack contract.

Gap findings come from **rule packs**: one YAML file per guideline in
`src/osfi_mrm/rules/packs/`. A rule is data, not code. The same validator and evaluator accept a
rule that a person writes and a rule that an agent proposes, and every pack reads the same
harvested evidence. To support another guideline (for example US SR 26-2, UK PRA SS1/23 or the EU
AI Act), add a pack. To check a new kind of evidence, add a harvester and one vocabulary field.

```
 guideline text ──► agent proposes rules ──► validate + dry-run ──► person reviews ──► pack YAML (Git)
                                                                                         │
 harvested evidence (registry) ─────────────────────────────► deterministic engine ◄────┘
                                                                     │
                                                       gap_findings + rule_catalog ──► app, Genie
```

The agent never writes a pack and never changes a finding. Findings come only from reviewed,
version-controlled YAML.

## The evidence vocabulary

`src/osfi_mrm/rules/evidence.py` lists the fields a rule may test. A rule sees one record per
model:

- the `model_inventory` row (top-level fields, plus `details.risk_tier` and
  `details.upstream_models`), and
- three collections filtered to the model: `edges` (`lineage_edges`), `snapshots`
  (`monitoring_snapshots`) and `signoffs` (`signoff_decisions`), and
- `approval_state`, derived from `signoffs` with the `signoff_status` rule (sign-off data contract
  0.3): `pending`, `approved`, `conditional`, or `rejected` for any latest approver decision other
  than `approve` or `condition`.

A rule that names any other field fails validation.

## The rule format

```yaml
- id: e23.data.lineage                 # unique; lower case, dots allowed
  title: Training data lineage is recorded
  dimension: data_lineage              # the gap dimension the finding reports under
  requirement: "3.2"                   # the guideline's own anchor
  requirement_title: Data used to develop the model is suitable for the intended use
  status: active                       # active | proposed (proposed rules raise no findings)
  source: authored                     # authored | agent
  citation: {section: "12", element_ids: [140, 141]}   # optional
  when:                                # the GAP condition
    count: edges
    where: {field: edge_type, op: eq, value: data}
    op: eq
    value: 0
  outcomes:                            # first match wins; the last has no `when`
    - severity: warn
      message: No data lineage edge recorded for this model.
      detail: No edge with edge_type='data' found in lineage_edges.
```

A condition is one of these forms:

| Form | Meaning |
|---|---|
| `{all: [...]}`, `{any: [...]}`, `{not: c}` | Combine conditions |
| `{field: f, op: o, value: v}` | Test one model field. Use `value_field: f2` to compare with another model field |
| `{count: edges\|snapshots\|signoffs, where: c, op: o, value: n}` | Count the items that match `where`, then compare the count. Inside `where`, `field` names an item field |

The operators are `is_null`, `not_null`, `truthy`, `falsy` and `past`, which take no value, and
`eq`, `ne`, `in`, `not_in`, `contains`, `gt`, `gte`, `lt` and `lte`, which take one value. Count
comparisons use `eq`, `ne`, `gt`, `gte`, `lt` and `lte`. A `message` or `detail` may contain only
`{field}` or `{field!r}`, where the field is a top-level model field.

## Evaluation

The refresh job evaluates the `active` rules of every pack for every model. It writes
`gap_findings` (with `rule_id`, `guideline` and `requirement`) and replaces `rule_catalog`. The
`osfi_e23` pack reproduces the earlier hand-coded rules exactly; `tests/unit/osfi_mrm/test_rule_parity.py`
compares the two on every combination of the fields they read.

## The agent-to-rule path

The path is the same for any guideline in the parsed regulation corpus:

1. **Read.** The job **OSFI MRM - propose rules (optional)** (`notebooks/09_propose_rules.py`)
   reads the guideline section by section.
2. **Propose.** For each section, the foundation model (`llm_endpoint`) receives the section text,
   the rule format and the evidence vocabulary. It returns rules, plus the requirements it judged
   *not automatable* from platform evidence. The notebook displays those requirements so that they
   stay visible as people processes.
3. **Validate and dry-run.** Each proposal is forced to `status: proposed` and `source: agent`,
   and is cited to the section and its `element_id`s. The pack validator then checks it. A valid
   rule is evaluated against the current registry, and `dry_run_hits` records how many models it
   would flag today.
4. **Review.** Candidates land in `rule_candidates` with status `proposed`. A person sets each one
   to `accepted` or `rejected`:

   ```sql
   UPDATE <catalog>.<registry_schema>.rule_candidates
   SET status = 'accepted', reviewed_by = current_user(), reviewed_at = current_timestamp()
   WHERE candidate_id = '<id>';
   ```

5. **Promote.** The last cell of the notebook renders the accepted candidates as pack YAML. Add
   that YAML to the pack file in a pull request. A promoted rule keeps `status: proposed` until
   you set it to `active`.

A later run does not overwrite a candidate that a person has already reviewed. The Coverage tab in
the app shows the candidates with their validation errors and dry-run counts.

### The parsed-corpus contract

The notebook reads guideline text through two Unity Catalog table functions in
`guideline_function_schema` (default: the registry schema):

| Function | Returns |
|---|---|
| `get_guideline_sections(guideline_name STRING)` | `section_id INT, section_title STRING, page_id INT, n_elements INT` |
| `get_guideline_section(guideline_name STRING, section INT)` | `element_id INT, content STRING, page_id INT` |

The job **OSFI MRM - load guidelines (optional)** builds them from PDFs in the `guidelines` volume
(see [agentic-evaluation.md](agentic-evaluation.md)); any other pipeline that provides the same
functions works too.
The `guideline_name` should match the pack's `guideline` key (for example,
`CA_OSFI_E-23_Model-Risk-Management_2027`), so that candidates and shipped rules share one key.

## Adding a guideline

1. Load the guideline into the parsed corpus.
2. Run the propose job with `guideline_name`, `pack` and `rule_prefix` set.
3. Review the candidates, then create `src/osfi_mrm/rules/packs/<pack>.yaml` with the `pack`,
   `version`, `guideline` and `title` keys and the accepted rules.
4. Set the rules you trust to `active`, deploy, and run the refresh job.

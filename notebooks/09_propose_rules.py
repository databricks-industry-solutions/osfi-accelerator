# Databricks notebook source
# MAGIC %md
# MAGIC # 09 · Propose rules from a guideline (agent to rule)
# MAGIC
# MAGIC Reads a supervisory guideline section by section from the parsed regulation corpus and
# MAGIC asks the foundation model to propose **deterministic** evidence rules in the rule-pack
# MAGIC language. Every proposal is validated and dry-run against the registry, then written to
# MAGIC `rule_candidates` as `proposed`. Nothing here changes a rule pack or a finding.
# MAGIC
# MAGIC **Needs** the guideline UC functions `get_guideline_sections(guideline_name)` and
# MAGIC `get_guideline_section(guideline_name, section)` (the parsed-corpus contract; see
# MAGIC `docs/rule-packs.md`). Set `guideline_function_schema` to the `catalog.schema` that holds
# MAGIC them.
# MAGIC
# MAGIC **Review**: use `python -m osfi_mrm.rules.review` to inspect, accept or reject candidates
# MAGIC with an authenticated reviewer and a rationale. The command validates immutable source
# MAGIC snapshots and detects concurrent review. Export accepted drafts, then publish through Git
# MAGIC review; see `docs/framework-controls-manual.md`. Coverage in the app displays candidates.

# COMMAND ----------

import re

from databricks.sdk import WorkspaceClient

from osfi_mrm.config import Settings, declare_widgets, identifier, require_llm_endpoint
from osfi_mrm.gaps.run import evidence_records, load_evidence
from osfi_mrm.harvest.write import write_rule_candidates
from osfi_mrm.rules.candidates import (
    accepted_yaml,
    candidate_rows,
    parse_proposals,
    query_endpoint,
    section_messages,
    source_citations,
)
from osfi_mrm.rules.review import checked_rule

declare_widgets(dbutils)
dbutils.widgets.text("guideline_name", "")
dbutils.widgets.text("sections", "")  # comma-separated section ids; blank = every section
dbutils.widgets.text("guideline_function_schema", "")  # catalog.schema of the guideline functions
dbutils.widgets.text("pack", "")  # target pack id; blank = derived from the guideline name
dbutils.widgets.text("rule_prefix", "")  # rule id prefix; blank = the pack id

settings = Settings.from_widgets(dbutils)
require_llm_endpoint(settings.llm_endpoint)  # AI is off unless llm_endpoint is set
guideline = dbutils.widgets.get("guideline_name").strip()
if not re.fullmatch(r"[A-Za-z0-9_.-]+", guideline or ""):
    raise ValueError("guideline_name is required (see list_guidelines())")
fn_schema = dbutils.widgets.get("guideline_function_schema").strip() or settings.registry
fn_schema = ".".join(identifier(p, "guideline_function_schema") for p in fn_schema.split("."))
pack = dbutils.widgets.get("pack").strip() or re.sub(r"[^a-z0-9]+", "_", guideline.lower())[:40]
prefix = dbutils.widgets.get("rule_prefix").strip() or pack
wanted = {s.strip() for s in dbutils.widgets.get("sections").split(",") if s.strip()}

toc = spark.sql(
    f"SELECT * FROM {fn_schema}.get_guideline_sections(:g)", args={"g": guideline}
).collect()
toc = [r for r in toc if not wanted or str(r["section_id"]) in wanted]
print(f"{guideline}: {len(toc)} section(s) to read")

# COMMAND ----------

w = WorkspaceClient()
records = evidence_records(*load_evidence(spark, settings))
all_rows, skipped = [], []
for sec in toc:
    elements = [
        r.asDict()
        for r in spark.sql(
            f"SELECT * FROM {fn_schema}.get_guideline_section(:g, :s)",
            args={"g": guideline, "s": int(sec["section_id"])},
        ).collect()
    ]
    if not elements:
        continue
    source_citations(elements)  # validate bounded source before sending it to the model
    reply = query_endpoint(
        w,
        settings.llm_endpoint,
        section_messages(guideline, sec["section_id"], sec["section_title"], elements, prefix),
    )
    proposals = parse_proposals(reply)
    skipped += [
        {"section": sec["section_id"], **s}
        for s in proposals["not_automatable"]
        if isinstance(s, dict)
    ]
    all_rows += candidate_rows(
        proposals,
        pack=pack,
        guideline=guideline,
        section=str(sec["section_id"]),
        element_ids=[int(e["element_id"]) for e in elements],
        proposed_by=settings.llm_endpoint,
        records=records,
        source_elements=elements,
    )

write_rule_candidates(spark, settings.catalog, settings.registry_schema, all_rows)
valid = sum(1 for r in all_rows if not r["validation_errors"])
print(
    f"{len(all_rows)} candidate(s), {valid} valid; {len(skipped)} requirement(s) judged "
    "not automatable"
)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Candidates and the requirements left to people

# COMMAND ----------

display(
    spark.sql(
        f"SELECT candidate_id, section, rule_id, status, dry_run_hits, validation_errors, rule_json "
        f"FROM {settings.table('rule_candidates')} WHERE guideline = :g ORDER BY section, rule_id",
        args={"g": guideline},
    )
)
if skipped:
    display(spark.createDataFrame(skipped))

# COMMAND ----------

# MAGIC %md
# MAGIC ## Promote accepted candidates
# MAGIC
# MAGIC Copy the YAML into the pack file (`src/osfi_mrm/rules/packs/<pack>.yaml`) in Git. Rules
# MAGIC arrive with `status: proposed`; change a rule to `active` when you want it to raise
# MAGIC findings.

# COMMAND ----------

accepted = [
    r.asDict()
    for r in spark.sql(
        f"SELECT * FROM {settings.table('rule_candidates')} "
        "WHERE guideline = :g AND status = 'accepted'",
        args={"g": guideline},
    ).collect()
]
for candidate in accepted:
    checked_rule(candidate)
print(accepted_yaml(accepted) or "No accepted candidates yet.")

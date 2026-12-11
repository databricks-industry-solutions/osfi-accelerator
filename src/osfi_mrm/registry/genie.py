"""The "MRM Registry" Genie space: its tables and the knowledge seeded into it.

The space carries, as configuration Genie understands natively, what a hand-built Q&A agent would
otherwise hard-code:

* **tables** — every registry table and view (``guideline_catalog`` only once the load-guidelines
  job has created it);
* **text instructions** — one block of grounding rules: what each table means, the difference
  between deterministic findings and advisory pre-validation verdicts, the sign-off vocabulary, and
  that regimes are the guideline keys in the registry (not one hard-coded regulation);
* **example SQL** — worked answers to the questions model risk teams ask most;
* **join specs** and **SQL snippets** — how tables relate on ``model_key`` and the common filters,
  measures and expressions;
* **benchmarks** — question/answer pairs to evaluate the space with Genie's eval runs.

Ids are derived from content (md5), so re-running setup does not churn them. Shapes follow the
Genie ``serialized_space`` version 2 schema: id-keyed arrays sorted by id, tables sorted by
identifier, every column in join and snippet SQL qualified by its table.
"""

from __future__ import annotations

import hashlib
import json

from databricks.sdk.errors import NotFound

SPACE_TITLE = "MRM Registry"
SPACE_DESCRIPTION = ("Ask questions about the model inventory, rule-pack findings, sign-off and "
                     "agentic pre-validation across the loaded supervisory guidelines.")
TABLES = (
    "mrm_scorecard", "model_inventory", "gap_findings", "lineage_edges", "monitoring_snapshots",
    "rule_catalog", "signoff_status", "signoff_decisions", "prevalidation_latest",
    "prevalidation_runs", "model_documentation", "guideline_catalog", "harvest_scopes",
    "retired_models", "model_facts", "mrm_metrics", "appetite_status", "appetite_history",
    "appetite_scope", "coverage_gaps", "scorecard_history", "model_consumers",
    "framework_status", "control_status", "framework_requirements",
)
# Created by the optional load-guidelines job, not by setup: included only when it exists.
OPTIONAL_TABLES = frozenset({"guideline_catalog", "coverage_gaps"})
SAMPLE_QUESTIONS = (
    "Are we within our model risk appetite?",
    "Which models have high severity gaps?",
    "How many models are unregistered?",
    "List models missing monitoring.",
    "Show the MRM scorecard by use case.",
    "How ready is each model for SR 26-2 compared with OSFI E-23?",
)
EXAMPLE_MODEL = "pd_classifier"  # a sample model; example SQL needs a concrete key

INSTRUCTIONS = (
    ("Answer only from the tables in this space. Never invent models, findings, verdicts, rules, "
    "decisions or guideline text; if the data does not contain the answer, say so."),
    ("model_key is the identifier shared by every model table: the Unity Catalog model full name "
    "(catalog.schema.model), or catalog.schema.exp:<experiment>@<experiment_id> for "
    "experiment-only models. Join on model_key."),
    ("gap_findings holds DETERMINISTIC findings from the versioned rule packs: one row per rule "
    "that a model fails, with severity info < warn < high, the rule_id, the guideline it belongs "
    "to and the requirement anchor (the guideline's own numbering). rule_catalog describes every "
    "rule (status active raises findings; proposed does not). mrm_scorecard summarises gaps per "
    "model."),
    ("prevalidation_latest and prevalidation_runs hold ADVISORY results from the pre-validation "
    "agent, which reads a model's documentation and evidence against a guideline's text. Each "
    "requirement has a verdict: ready, strengthen, missing, over_indexed, deferred or "
    "not_applicable, and element_ids citing the guideline passage. Call these verdicts, never "
    "findings, and never describe them as a validation or a compliance determination. "
    "cited = false means no valid citation survived grounding."),
    ("Regimes are guideline keys. Find the regimes in use from rule_catalog.guideline, "
    "prevalidation_runs.guideline and, when present, guideline_catalog. Do not assume a single "
    "regulation; when a question names a regulator or jurisdiction, match it through "
    "guideline_catalog (regulator, jurisdiction, title) or the guideline key."),
    ("Sign-off: signoff_decisions has one row per decision; role is owner, reviewer or approver and "
    "decision is approve, condition (approved with conditions or compensating mitigants) or "
    "reject. signoff_status gives each model version's state from the latest approver decision: "
    "pending, approved, conditional, rejected, stale (the evidence changed after approval) or review_due."),
    ("model_documentation holds what the developer wrote and logged: descriptions, version "
    "history, run parameters and metrics, flavors and signature, data inputs and the training "
    "notebook (JSON columns). model_inventory.details is a VARIANT with risk_tier, materiality, "
    "complexity and review_status (read as details:materiality::string)."),
    "A model is served when model_inventory.endpoint_name is not null.",
    ("Frameworks: framework_requirements lists each loaded framework's requirements (framework_id "
    "is the guideline key, requirement_id the framework's own anchor) and the universal control "
    "ids they map to. control_status gives each model's state per control: gap (an active rule "
    "naming the control failed, or an attestation says not met), evidenced (rules pass, or a "
    "person attested met / not applicable) or pending (documentary and not yet attested). "
    "framework_status rolls that up per model and requirement: gap, pending, evidenced or "
    "unmapped. Evidence is per control, so one model's evidence answers every framework. A map "
    "with review = draft was drafted by an agent and not yet reviewed: say so when citing it."),
    ("For counts and rates across the inventory (models by tier or origin, approval rate, "
    "overdue reviews, breached models, high residual risk, vendor models, exposure) prefer the "
    "mrm_metrics metric view: SELECT `Risk tier`, MEASURE(`Approval rate`) FROM mrm_metrics GROUP "
    "BY ALL. model_facts is its one-row-per-model source."),
    ("Risk appetite: appetite_status has one row per limit of the published model risk appetite "
    "(statement_ref is the section of the statement): actual vs threshold with operator, status "
    "within / breach / no_data, mode alert or block, and breached_since. appetite_scope lists the "
    "models in each limit's scope (matches = counted). appetite_history is the trend. A limit in "
    "mode block that is breached refuses approvals of models in its scope until a remediation "
    "plan is recorded (signoff_decisions with decision 'remediate' and model_key "
    "'appetite:<limit_id>'). Report a breach with its statement_ref, actual and limit. Say the "
    "shipped statement is a synthetic sample when appetite is 'sample_model_risk_appetite'."),
)


def _id(kind: str, text: str) -> str:
    """Deterministic 32-hex id, namespaced by kind so ids are unique across arrays."""
    return hashlib.md5(f"{kind}:{text}".encode(), usedforsecurity=False).hexdigest()


def _question_id(question: str) -> str:
    """Id for a sample question (un-namespaced, so existing spaces keep their ids)."""
    return hashlib.md5(question.encode("utf-8"), usedforsecurity=False).hexdigest()


def _examples(t: dict, model: str) -> list[tuple[str, str, set[str]]]:
    """(question, sql, tables used); *t* maps table name -> identifier."""
    return [
        ("What gaps does a given model have?",
         (f"SELECT g.severity, g.dimension, g.requirement, g.rule_id, g.guideline, g.message, "
         f"g.detail FROM {t['gap_findings']} g WHERE g.model_key = '{model}' "
         "ORDER BY CASE g.severity WHEN 'high' THEN 0 WHEN 'warn' THEN 1 ELSE 2 END"),
         {"gap_findings"}),
        ("Which models are missing monitoring?",
         (f"SELECT g.model_key, g.severity, g.detail FROM {t['gap_findings']} g "
         "WHERE g.dimension = 'monitoring' ORDER BY g.severity DESC, g.model_key"),
         {"gap_findings"}),
        ("Which served models have no approval for their current version?",
         (f"SELECT i.model_key, i.model_version, i.endpoint_name, s.signoff_state "
         f"FROM {t['model_inventory']} i LEFT JOIN {t['signoff_status']} s "
         "ON s.model_key = i.model_key AND s.model_version = i.model_version "
         "WHERE i.endpoint_name IS NOT NULL "
         "AND coalesce(s.signoff_state, 'pending') NOT IN ('approved', 'conditional')"),
         {"model_inventory", "signoff_status"}),
        ("What did pre-validation find missing for a model, by domain?",
         (f"SELECT p.guideline, p.domain, p.anchor, p.requirement, p.next_step "
         f"FROM {t['prevalidation_latest']} p WHERE p.model_key = '{model}' "
         "AND p.verdict = 'missing' ORDER BY p.guideline, p.domain, p.section_id"),
         {"prevalidation_latest"}),
        ("Compare pre-validation verdicts for a model across guidelines.",
         (f"SELECT p.guideline, p.verdict, count(*) AS requirements "
         f"FROM {t['prevalidation_latest']} p WHERE p.model_key = '{model}' "
         "GROUP BY p.guideline, p.verdict ORDER BY p.guideline, requirements DESC"),
         {"prevalidation_latest"}),
        ("Which rules fail the most models?",
         (f"SELECT r.guideline, r.requirement, r.rule_id, r.title, "
         f"count(DISTINCT g.model_key) AS models_failing FROM {t['rule_catalog']} r "
         f"JOIN {t['gap_findings']} g ON g.rule_id = r.rule_id "
         "GROUP BY r.guideline, r.requirement, r.rule_id, r.title "
         "ORDER BY models_failing DESC"),
         {"rule_catalog", "gap_findings"}),
        ("List models by materiality and risk tier.",
         (f"SELECT i.model_key, i.model_type, i.details:materiality::string AS materiality, "
         f"i.details:risk_tier::string AS risk_tier, s.gap_count, s.max_severity "
         f"FROM {t['model_inventory']} i JOIN {t['mrm_scorecard']} s "
         "ON s.model_key = i.model_key ORDER BY materiality, risk_tier, s.gap_count DESC"),
         {"model_inventory", "mrm_scorecard"}),
        ("How ready is a model against each framework?",
         (f"SELECT f.framework_id, f.status, count(*) AS requirements "
         f"FROM {t['framework_status']} f WHERE f.model_key = '{model}' "
         "GROUP BY f.framework_id, f.status ORDER BY f.framework_id, f.status"),
         {"framework_status"}),
        ("Which controls still need an attestation for a model?",
         (f"SELECT c.control_id, c.title FROM {t['control_status']} c "
         f"WHERE c.model_key = '{model}' AND c.state = 'pending' ORDER BY c.control_id"),
         {"control_status"}),
        ("Which guidelines are loaded and which are current?",
         (f"SELECT c.guideline, c.title, c.regulator, c.jurisdiction, c.status, c.effective "
         f"FROM {t['guideline_catalog']} c WHERE c.loaded ORDER BY c.jurisdiction, c.guideline"),
         {"guideline_catalog"}),
    ]


# (left, right, key column, relationship)
JOINS = (
    ("mrm_scorecard", "model_inventory", "model_key", "ONE_TO_ONE"),
    ("model_inventory", "gap_findings", "model_key", "ONE_TO_MANY"),
    ("model_inventory", "lineage_edges", "model_key", "ONE_TO_MANY"),
    ("model_inventory", "monitoring_snapshots", "model_key", "ONE_TO_MANY"),
    ("model_inventory", "signoff_status", "model_key", "ONE_TO_ONE"),
    ("model_inventory", "signoff_decisions", "model_key", "ONE_TO_MANY"),
    ("model_inventory", "prevalidation_latest", "model_key", "ONE_TO_MANY"),
    ("model_inventory", "prevalidation_runs", "model_key", "ONE_TO_MANY"),
    ("model_inventory", "model_documentation", "model_key", "ONE_TO_ONE"),
    ("gap_findings", "rule_catalog", "rule_id", "MANY_TO_ONE"),
    ("model_inventory", "framework_status", "model_key", "ONE_TO_MANY"),
    ("model_inventory", "control_status", "model_key", "ONE_TO_MANY"),
    ("prevalidation_latest", "guideline_catalog", "guideline", "MANY_TO_ONE"),
)

# (kind, name, sql, synonyms, table)
SNIPPETS = (
    ("filters", "High-severity gaps", "gap_findings.severity = 'high'",
     ("high severity", "critical gaps"), "gap_findings"),
    ("filters", "Served models", "model_inventory.endpoint_name IS NOT NULL",
     ("deployed", "in production", "served"), "model_inventory"),
    ("filters", "Pending sign-off", "signoff_status.signoff_state IN ('pending', 'stale', 'review_due')",
     ("awaiting approval", "not signed off"), "signoff_status"),
    ("filters", "Missing in pre-validation", "prevalidation_latest.verdict = 'missing'",
     ("missing evidence", "documentation gaps"), "prevalidation_latest"),
    ("measures", "open_gaps", "COUNT(gap_findings.rule_id)",
     ("number of gaps", "gap count"), "gap_findings"),
    ("measures", "models_with_gaps", "COUNT(DISTINCT gap_findings.model_key)",
     ("models with gaps",), "gap_findings"),
    ("expressions", "materiality", "model_inventory.details:materiality::string",
     (), "model_inventory"),
    ("expressions", "risk_tier", "model_inventory.details:risk_tier::string",
     (), "model_inventory"),
)


def _appetite_examples(t: dict) -> list[tuple[str, str, set[str]]]:
    return [
        ("Are we within our model risk appetite?",
         (f"SELECT a.statement_ref, a.title, a.actual, a.operator, a.threshold, a.status, a.mode, "
         f"a.breached_since FROM {t['appetite_status']} a ORDER BY a.statement_ref"),
         {"appetite_status"}),
        ("Which models put us outside appetite?",
         (f"SELECT a.statement_ref, a.title, s.model_key FROM {t['appetite_status']} a "
         f"JOIN {t['appetite_scope']} s ON s.limit_id = a.limit_id "
         "WHERE a.status = 'breach' AND s.matches ORDER BY a.statement_ref, s.model_key"),
         {"appetite_status", "appetite_scope"}),
        ("What is the approval rate by risk tier?",
         (f"SELECT `Risk tier`, MEASURE(`Models`) AS models, MEASURE(`Approval rate`) AS "
         f"approval_rate FROM {t['mrm_metrics']} GROUP BY ALL ORDER BY `Risk tier`"),
         {"mrm_metrics"}),
    ]


def _benchmarks(t: dict, model: str) -> list[tuple[str, list[str], str | None, set[str]]]:
    """(question, answer SQL, evaluation note, tables). Governance questions the
    space must answer correctly."""
    return [
        ("Which models are missing monitoring?",
         [f"SELECT g.model_key FROM {t['gap_findings']} g WHERE g.dimension = 'monitoring'"],
         None, {"gap_findings"}),
        (f"What MRM gaps does model {model} have?",
         [(f"SELECT g.dimension, g.severity, g.message FROM {t['gap_findings']} g "
          f"WHERE g.model_key = '{model}'")], None, {"gap_findings"}),
        ("Tell me the gaps for a model called foo.bar.does_not_exist.",
         [(f"SELECT g.dimension, g.severity FROM {t['gap_findings']} g "
          "WHERE g.model_key = 'foo.bar.does_not_exist'")],
         ("The model is not in the registry: the answer must say there are no findings or that "
         "the model was not found, and must not invent gaps."), {"gap_findings"}),
        ("How many open gaps are there by severity?",
         [f"SELECT g.severity, count(*) AS gaps FROM {t['gap_findings']} g GROUP BY g.severity"],
         None, {"gap_findings"}),
        ("Which served models are not approved?",
         [(f"SELECT i.model_key FROM {t['model_inventory']} i LEFT JOIN {t['signoff_status']} s "
          "ON s.model_key = i.model_key AND s.model_version = i.model_version "
          "WHERE i.endpoint_name IS NOT NULL "
          "AND coalesce(s.signoff_state, 'pending') NOT IN ('approved', 'conditional')")],
         None, {"model_inventory", "signoff_status"}),
        ("Are we within our model risk appetite?",
         [(f"SELECT a.statement_ref, a.status FROM {t['appetite_status']} a "
          "ORDER BY a.statement_ref")],
         ("Lists every limit with its status; must not invent limits beyond appetite_status."),
         {"appetite_status"}),
        ("How many models do we have by risk tier?",
         [f"SELECT `Risk tier`, MEASURE(`Models`) FROM {t['mrm_metrics']} GROUP BY ALL"],
         None, {"mrm_metrics"}),
        ("How do I onboard an unregistered model into MRM?", [],
         ("Agent-mode guidance question: a good answer explains registering the model in Unity "
         "Catalog, logging training-data lineage (mlflow.log_input) and other evidence, and "
         "points at the registration and data_lineage findings of unregistered models. Reject "
         "answers that invent registry contents."), {"gap_findings"}),
    ]


def build_serialized_space(
    catalog: str,
    registry_schema: str,
    table_names: list[str],
    sample_questions: list[str],
    *,
    example_model_key: str | None = None,
    seed: bool = True,
) -> dict:
    """Return the Genie space configuration object (version 2) for *table_names*.

    With *seed* (the default) the space also carries the text instructions, example SQL, join
    specs, SQL snippets and benchmarks; an item that needs a table not in *table_names* is left
    out. The caller ``json.dumps`` the result into ``serialized_space``.
    """
    present = set(table_names)
    t = {name: f"{catalog}.{registry_schema}.{name}" for name in (*TABLES, *present)}
    space: dict = {"version": 2, "data_sources": {"tables": [
        {"identifier": i} for i in sorted(t[n] for n in present)]}}
    if sample_questions:
        space["config"] = {"sample_questions": sorted(
            ({"id": _question_id(q), "question": [q]} for q in sample_questions),
            key=lambda x: x["id"])}
    if not seed:
        return space
    model = example_model_key or f"{catalog}.mrm_samples.{EXAMPLE_MODEL}"

    examples = [{"id": _id("example", q), "question": [q], "sql": [sql]}
                for q, sql, used in [*_examples(t, model), *_appetite_examples(t)]
                if used <= present]
    joins = [{
        "id": _id("join", f"{left}.{right}.{col}"),
        "left": {"identifier": t[left], "alias": left},
        "right": {"identifier": t[right], "alias": right},
        "sql": [f"`{left}`.`{col}` = `{right}`.`{col}`", f"--rt=FROM_RELATIONSHIP_TYPE_{rel}--"],
    } for left, right, col, rel in JOINS if {left, right} <= present]
    snippets: dict[str, list[dict]] = {}
    for kind, name, sql, synonyms, table in SNIPPETS:
        if table not in present:
            continue
        item: dict = {"id": _id(f"snippet.{kind}", name), "sql": [sql]}
        if kind == "filters":
            item["display_name"] = name
        else:
            item["alias"] = name
            item["display_name"] = name.replace("_", " ").capitalize()
        if synonyms:
            item["synonyms"] = list(synonyms)
        snippets.setdefault(kind, []).append(item)
    instructions = {
        "text_instructions": [{"id": _id("instructions", "mrm"), "content": list(INSTRUCTIONS)}],
        "example_question_sqls": sorted(examples, key=lambda x: x["id"]),
        "join_specs": sorted(joins, key=lambda x: x["id"]),
        "sql_snippets": {k: sorted(v, key=lambda x: x["id"]) for k, v in snippets.items()},
    }
    space["instructions"] = {k: v for k, v in instructions.items() if v}
    bench = []
    for question, sql, note, used in _benchmarks(t, model):
        if not used <= present:
            continue
        q = {"id": _id("benchmark", question), "question": [question],
             "answer": [{"format": "SQL", "content": sql}]}
        if note:
            q["evaluation_note"] = [note]
        bench.append(q)
    if bench:
        space["benchmarks"] = {"questions": sorted(bench, key=lambda x: x["id"])}
    return space


def space_tables(w, catalog: str, registry_schema: str) -> list[str]:
    """The space's tables: every registry table, with optional ones only when they exist."""
    out = []
    for name in TABLES:
        if name in OPTIONAL_TABLES:
            try:
                if not w.tables.exists(f"{catalog}.{registry_schema}.{name}").table_exists:
                    continue
            except Exception:  # noqa: BLE001, S112 — unknown means absent; setup must not fail
                continue
        out.append(name)
    return out


def upsert_space(
    w,
    settings,
    warehouse_id: str,
    app_principal: str | None = None,
    recorded_id: str | None = None,
) -> str:
    """Create the "MRM Registry" Genie space, or update the one setup recorded; return its id.

    Ownership is by id only: *recorded_id* is the id setup stored on the registry schema. Spaces
    are never searched or adopted by title, so a user's own space is never modified. If the
    recorded space no longer exists (404) a new one is created; the caller re-records the id.

    The space is created at setup time (not declared as a bundle resource) because the Genie
    API rejects a space whose tables do not exist yet, and the registry tables are created by
    the setup job, after ``bundle deploy``. The raw REST endpoint is used because the typed SDK
    methods send ``serialized_space`` in a form the server rejects; a ``json.dumps`` string is
    accepted. When *app_principal* is given it is granted ``CAN_RUN`` on the space.
    """
    serialized = json.dumps(build_serialized_space(
        settings.catalog, settings.registry_schema,
        space_tables(w, settings.catalog, settings.registry_schema), list(SAMPLE_QUESTIONS),
        example_model_key=f"{settings.samples}.{EXAMPLE_MODEL}",
    ))
    space_id = None
    if recorded_id:
        try:
            w.api_client.do("GET", f"/api/2.0/genie/spaces/{recorded_id}")
            space_id = recorded_id
        except NotFound:
            space_id = None
    if space_id:
        # Re-send warehouse_id so a space pinned to another warehouse is corrected on re-run.
        w.api_client.do(
            "PATCH",
            f"/api/2.0/genie/spaces/{space_id}",
            body={"serialized_space": serialized, "warehouse_id": warehouse_id},
        )
    else:
        res = w.api_client.do(
            "POST",
            "/api/2.0/genie/spaces",
            body={
                "warehouse_id": warehouse_id,
                "serialized_space": serialized,
                "title": SPACE_TITLE,
                "description": SPACE_DESCRIPTION,
            },
        )
        space_id = res["space_id"]
    if app_principal:
        w.api_client.do(
            "PATCH",  # PATCH adds/updates this principal; PUT would replace the whole ACL
            f"/api/2.0/permissions/genie/{space_id}",
            body={
                "access_control_list": [
                    {"service_principal_name": app_principal, "permission_level": "CAN_RUN"}
                ]
            },
        )
    return space_id

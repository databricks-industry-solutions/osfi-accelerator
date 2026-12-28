"""Framework storage: the ``frameworks`` volume, its seed, and the registry tables and views.

Volume layout (``/Volumes/<catalog>/<registry_schema>/frameworks``)::

    maps/      framework maps, one ``<framework_id>.yaml`` each (seeded, agent-drafted or edited)
    notes/     ``<framework_id>.txt``: what the parse agent's checks changed or rejected

Source documents are the guideline corpus (``guidelines/raw/<guideline>.pdf``, parsed into
``guideline_elements`` by the load-guidelines job); a map's ``framework_id`` is that guideline key.

The setup job seeds ``maps/`` from the repo's ``frameworks/`` folder, overwriting files with the
same name, so maps Databricks maintains stay current. To change a seeded map, edit it in your fork
of the repo (or copy it under a new id). The load step reloads ``maps/`` into ``controls`` and
``framework_requirements``.

Evidence is held per model and **control**, never per framework, so it is collected once and every
framework reads it:

* ``control_status`` (view): per model x control, ``gap`` / ``evidenced`` / ``pending``, from the
  active rules that name the control (``rule_catalog.controls`` + ``gap_findings``) and from the
  latest valid attestation (``control_attestations``);
* ``framework_status`` (view): per model x framework requirement, rolled up from the controls the
  requirement maps to;
* ``control_status_history``: a snapshot of ``control_status`` per load, for "as at" questions.
"""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

import yaml

from osfi_mrm.config import Settings
from osfi_mrm.frameworks.contract import (
    ContractError,
    active_control_ids,
    load_controls,
    validate_framework,
)

VOLUME = "frameworks"
MAPS = "maps"
NOTES = "notes"
ATTESTATION_STATUSES = ("met", "not_met", "not_applicable")


def volume_path(settings: Settings) -> Path:
    return Path(f"/Volumes/{settings.catalog}/{settings.registry_schema}/{VOLUME}")


def framework_ddl(catalog: str, schema: str) -> list[str]:
    r = f"{catalog}.{schema}"
    return [
        f"CREATE VOLUME IF NOT EXISTS {r}.{VOLUME}",
        f"""CREATE TABLE IF NOT EXISTS {r}.controls (
    control_id STRING,
    domain STRING,
    stage STRING,
    title STRING,
    description STRING,
    deprecated BOOLEAN
) USING DELTA""",
        f"""CREATE TABLE IF NOT EXISTS {r}.framework_requirements (
    framework_id STRING,
    framework_title STRING,
    issuer STRING,
    jurisdiction STRING,
    version STRING,
    review STRING,
    reviewed_by STRING,
    reviewed_at STRING,
    ordinal INT,
    requirement_id STRING,
    title STRING,
    quote STRING,
    page INT,
    controls ARRAY<STRING>,
    rationale STRING,
    source_document STRING,
    loaded_at TIMESTAMP
) USING DELTA""",
        # Append-only, written by people (app or SQL): the latest valid row per model x control
        # wins. model_key '*' attests an institution-wide control (an MRM policy, roles) for
        # every model; model_version NULL means every version; valid_until NULL means no expiry.
        f"""CREATE TABLE IF NOT EXISTS {r}.control_attestations (
    attestation_id STRING,
    model_key STRING,
    model_version STRING,
    control_id STRING,
    status STRING,
    evidence_uri STRING,
    note STRING,
    attested_by STRING,
    attested_at TIMESTAMP,
    valid_until DATE,
    identity_source STRING,
    source_system STRING
) USING DELTA TBLPROPERTIES ('delta.appendOnly' = 'true')""",
        f"""CREATE TABLE IF NOT EXISTS {r}.control_status_history (
    snapshot_at TIMESTAMP,
    model_key STRING,
    model_version STRING,
    control_id STRING,
    state STRING,
    rules ARRAY<STRING>,
    failing_rules ARRAY<STRING>,
    attestation_id STRING,
    attestation STRING
) USING DELTA""",
    ]


_SEVERITY_RANK = "CASE {c} WHEN 'high' THEN 3 WHEN 'warn' THEN 2 WHEN 'info' THEN 1 END"
_RANK_SEVERITY = "CASE {c} WHEN 3 THEN 'high' WHEN 2 THEN 'warn' WHEN 1 THEN 'info' END"


def control_status_view_ddl(catalog: str, schema: str) -> str:
    """Per model x active control: ``state`` and the evidence behind it.

    ``gap``: an active rule naming the control fired for the model, or the latest valid
    attestation is ``not_met``. ``evidenced``: rules name the control and none fired, or a person
    attested ``met`` / ``not_applicable``. ``pending``: no rule names the control and nobody has
    attested it, so the evidence is documentary and not yet assessed.
    """
    r = f"{catalog}.{schema}"
    return f"""CREATE OR REPLACE VIEW {r}.control_status AS
WITH rule_controls AS (
    SELECT rule_id, title AS rule_title, explode(controls) AS control_id
    FROM {r}.rule_catalog WHERE status = 'active'
),
rules AS (
    SELECT control_id, array_sort(collect_set(rule_id)) AS rules
    FROM rule_controls GROUP BY control_id
),
fails AS (
    SELECT g.model_key, rc.control_id,
           array_sort(collect_set(g.rule_id)) AS failing_rules,
           max({_SEVERITY_RANK.format(c='g.severity')}) AS sev_rank,
           max(g.analyzed_at) AS analyzed_at
    FROM {r}.gap_findings g JOIN rule_controls rc ON rc.rule_id = g.rule_id
    GROUP BY g.model_key, rc.control_id
),
att AS (
    SELECT i.model_key AS for_model, a.*,
           row_number() OVER (PARTITION BY i.model_key, a.control_id
                              ORDER BY a.attested_at DESC) AS rn
    FROM {r}.control_attestations a
    JOIN {r}.model_inventory i ON i.model_key = a.model_key OR a.model_key = '*'
    WHERE a.status IN ('met', 'not_met', 'not_applicable')
      AND (a.model_version IS NULL OR a.model_version = i.model_version)
      AND (a.valid_until IS NULL OR a.valid_until >= current_date())
)
SELECT i.model_key, i.model_version, c.control_id, c.domain, c.stage, c.title,
       CASE WHEN size(f.failing_rules) > 0 OR a.status = 'not_met' THEN 'gap'
            WHEN a.status IN ('met', 'not_applicable') OR ru.rules IS NOT NULL THEN 'evidenced'
            ELSE 'pending' END AS state,
       ru.rules IS NOT NULL AS automated,
       coalesce(ru.rules, array()) AS rules,
       coalesce(f.failing_rules, array()) AS failing_rules,
       {_RANK_SEVERITY.format(c='f.sev_rank')} AS max_severity,
       a.attestation_id, a.status AS attestation, a.model_key = '*' AS attested_for_all,
       a.evidence_uri, a.note AS attestation_note, a.attested_by, a.attested_at, a.valid_until
FROM {r}.model_inventory i
CROSS JOIN (SELECT * FROM {r}.controls WHERE NOT coalesce(deprecated, false)) c
LEFT JOIN rules ru ON ru.control_id = c.control_id
LEFT JOIN fails f ON f.model_key = i.model_key AND f.control_id = c.control_id
LEFT JOIN att a ON a.for_model = i.model_key AND a.control_id = c.control_id AND a.rn = 1"""


def framework_status_view_ddl(catalog: str, schema: str) -> str:
    """Per model x framework requirement, rolled up from ``control_status``.

    status: ``gap`` (a mapped control is in gap), ``pending`` (none in gap, but a mapped control
    awaits attestation), ``evidenced`` (every mapped control is evidenced, by rules or by
    attestation), ``unmapped`` (no control maps, so the registry holds no evidence for it).
    """
    r = f"{catalog}.{schema}"
    return f"""CREATE OR REPLACE VIEW {r}.framework_status AS
WITH rq AS (
    SELECT framework_id, framework_title, review, ordinal, requirement_id, title,
           explode_outer(controls) AS control_id
    FROM {r}.framework_requirements
),
per AS (
    SELECT i.model_key, rq.framework_id, rq.framework_title, rq.review, rq.ordinal,
           rq.requirement_id, rq.title,
           count(rq.control_id) AS n_controls,
           count_if(cs.state = 'gap') AS n_gap,
           count_if(cs.state = 'pending') AS n_pending,
           max({_SEVERITY_RANK.format(c='cs.max_severity')}) AS sev_rank,
           array_sort(collect_set(CASE WHEN cs.state = 'gap' THEN cs.control_id END))
               AS failing_controls,
           array_sort(collect_set(CASE WHEN cs.state = 'pending' THEN cs.control_id END))
               AS pending_controls,
           array_sort(collect_set(CASE WHEN cs.automated THEN cs.control_id END))
               AS automated_controls,
           array_sort(collect_set(CASE WHEN cs.attestation IS NOT NULL THEN cs.control_id END))
               AS attested_controls,
           array_sort(array_distinct(flatten(collect_list(cs.failing_rules)))) AS failing_rules
    FROM {r}.model_inventory i
    CROSS JOIN rq
    LEFT JOIN {r}.control_status cs
        ON cs.model_key = i.model_key AND cs.control_id = rq.control_id
    GROUP BY ALL
)
SELECT model_key, framework_id, framework_title, review, ordinal, requirement_id, title,
       CASE WHEN n_controls = 0 THEN 'unmapped'
            WHEN n_gap > 0 THEN 'gap'
            WHEN n_pending > 0 THEN 'pending'
            ELSE 'evidenced' END AS status,
       {_RANK_SEVERITY.format(c='sev_rank')} AS max_severity,
       failing_controls, pending_controls, automated_controls, attested_controls, failing_rules
FROM per"""


def snapshot_statement(catalog: str, schema: str) -> str:
    """Append the current ``control_status`` to ``control_status_history`` (one timestamp)."""
    r = f"{catalog}.{schema}"
    return f"""INSERT INTO {r}.control_status_history
SELECT current_timestamp(), model_key, model_version, control_id, state, rules, failing_rules,
       attestation_id, attestation
FROM {r}.control_status"""


def seed_maps(seed_dir: Path, maps_dir: Path) -> list[str]:
    """Copy every ``*.yaml`` in *seed_dir* into *maps_dir* (overwriting); return the names."""
    maps_dir.mkdir(parents=True, exist_ok=True)
    copied = []
    for src in sorted(seed_dir.glob("*.yaml")):
        shutil.copyfile(src, maps_dir / src.name)
        copied.append(src.name)
    return copied


def read_maps(maps_dir: Path, control_ids: set[str]) -> list[dict]:
    """Load and validate every map in *maps_dir*; raise ``ContractError`` listing all problems.

    The file name must be ``<framework_id>.yaml`` so a map can be found by id.
    """
    docs, errors = [], []
    for path in sorted(maps_dir.glob("*.yaml")):
        try:
            doc = validate_framework(yaml.safe_load(path.read_text("utf-8")), control_ids)
        except ContractError as e:
            errors.append(f"{path.name}: {e}")
            continue
        except yaml.YAMLError as e:
            errors.append(f"{path.name}: invalid YAML ({e})")
            continue
        if path.stem != doc["framework_id"]:
            errors.append(f"{path.name}: file name must be {doc['framework_id']}.yaml")
            continue
        docs.append(doc)
    if errors:
        raise ContractError("framework maps", errors)
    return docs


def control_rows(controls: list[dict]) -> list[dict]:
    return [{"control_id": c["id"], "domain": c["domain"], "stage": c["stage"],
             "title": c["title"],
             "description": " ".join(c["description"].split()),
             "deprecated": bool(c.get("deprecated", False))} for c in controls]


def requirement_rows(docs: list[dict], loaded_at: datetime) -> list[dict]:
    rows = []
    for d in docs:
        for i, r in enumerate(d["requirements"], start=1):
            rows.append({
                "framework_id": d["framework_id"], "framework_title": d["title"],
                "issuer": d.get("issuer"), "jurisdiction": d.get("jurisdiction"),
                "version": None if d.get("version") is None else str(d["version"]),
                "review": d["review"], "reviewed_by": d.get("reviewed_by"),
                "reviewed_at": None if d.get("reviewed_at") is None else str(d["reviewed_at"]),
                "ordinal": i, "requirement_id": str(r["id"]),
                "title": r["title"],
                "quote": " ".join(r["quote"].split()), "page": r.get("page"),
                "controls": list(r["controls"]), "rationale": r.get("rationale"),
                "source_document": d["source"].get("document") or d["source"].get("url"),
                "loaded_at": loaded_at,
            })
    return rows


def load_frameworks(spark, settings: Settings) -> dict:
    """Validate every map in the volume and replace the two framework tables with them."""
    controls = load_controls()
    docs = read_maps(volume_path(settings) / MAPS, active_control_ids(controls))
    loaded_at = datetime.now(UTC)
    reqs = requirement_rows(docs, loaded_at)
    _overwrite(spark, settings.table("controls"), control_rows(controls))
    _overwrite(spark, settings.table("framework_requirements"), reqs)
    spark.sql(snapshot_statement(settings.catalog, settings.registry_schema))
    return {"frameworks": sorted(d["framework_id"] for d in docs), "requirements": len(reqs),
            "drafts": sorted(d["framework_id"] for d in docs if d["review"] == "draft")}


def _overwrite(spark, table: str, rows: list[dict]) -> None:
    schema = spark.table(table).schema
    (spark.createDataFrame(rows, schema=schema).write.mode("overwrite")
     .option("overwriteSchema", "true").saveAsTable(table))

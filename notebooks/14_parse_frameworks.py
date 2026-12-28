# Databricks notebook source
# MAGIC %md
# MAGIC # 14 · Parse guidelines into draft framework maps
# MAGIC
# MAGIC For every guideline in the parsed corpus (`guideline_elements`, loaded by the
# MAGIC **load guidelines** job) that has no map yet (`maps/<guideline>.yaml` in the `frameworks`
# MAGIC volume), or only the guidelines named in `guidelines`, this notebook:
# MAGIC
# MAGIC 1. reads the guideline's page text and headings from the corpus (no second parse);
# MAGIC 2. asks the `llm_endpoint` model, a page-aligned chunk at a time and in parallel, for the
# MAGIC    document's requirement units mapped to the universal control catalog. With the
# MAGIC    `framework_ledger` parameter set (optional; see docs/configuration.md), the
# MAGIC    parse is idempotent: it uses the same Lakebase ledger as the deployed parse agent, so a
# MAGIC    document either of them has parsed is served from the ledger (docs/frameworks.md);
# MAGIC 3. keeps only what is grounded in the source (`osfi_mrm.frameworks.parse.ground`): printed
# MAGIC    anchors, verbatim quotes, and a verbatim evidence phrase for every mapped control;
# MAGIC 4. takes the title, issuer, jurisdiction and effective date from `guideline_catalog`,
# MAGIC    validates the result against `osfi-mrm/framework@1`, writes it with `review: draft`, and
# MAGIC    writes what the checks changed or rejected to `notes/<guideline>.txt` for the reviewer.
# MAGIC
# MAGIC To re-parse a guideline, delete its map or name it in `guidelines`.

# COMMAND ----------

import yaml
from databricks.sdk import WorkspaceClient
from databricks.sdk.config import Config

from osfi_mrm.config import Settings, declare_widgets, require_llm_endpoint
from osfi_mrm.frameworks.contract import (
    ContractError,
    active_control_ids,
    load_controls,
    validate_framework,
    with_automation,
)
from osfi_mrm.frameworks.extract import corpus_pages
from osfi_mrm.frameworks.idempotent import parse_idempotent
from osfi_mrm.frameworks.parse import (
    MODEL_CALL_TIMEOUT_S,
    catalog_metadata,
    parse_framework,
    request_body,
    response_text,
)
from osfi_mrm.frameworks.store import MAPS, NOTES, volume_path
from osfi_mrm.rules.pack import automated_controls

declare_widgets(dbutils)
dbutils.widgets.text("framework_ledger", "")
dbutils.widgets.text("guidelines", "")
settings = Settings.from_widgets(dbutils)
require_llm_endpoint(settings.llm_endpoint)  # AI is off unless llm_endpoint is set
# Lakebase Autoscaling project of the idempotency ledger (resources/ledger.yml); blank = no ledger.
ledger_project = dbutils.widgets.get("framework_ledger").strip()
# Comma-separated guideline keys to (re)parse even if a map exists; blank = every unmapped one.
wanted = [g.strip() for g in dbutils.widgets.get("guidelines").split(",") if g.strip()]
volume = volume_path(settings)
for sub in (MAPS, NOTES):
    (volume / sub).mkdir(parents=True, exist_ok=True)
controls = with_automation(load_controls(), automated_controls())
catalog = {r["guideline"]: r.asDict() for r in
           spark.table(settings.table("guideline_catalog")).collect()}
corpus = sorted(r.guideline for r in spark.sql(
    f"SELECT DISTINCT guideline FROM {settings.table('guideline_elements')}").collect())
todo = ([g for g in corpus if g in wanted] if wanted else
        [g for g in corpus if not (volume / MAPS / f"{g}.yaml").exists()])
missing = sorted(set(wanted) - set(corpus))
if missing:
    raise ValueError(f"not in the parsed corpus (run load guidelines first): {missing}")
print(f"to parse: {todo}")

# COMMAND ----------

w = WorkspaceClient(config=Config(http_timeout_seconds=MODEL_CALL_TIMEOUT_S))
ledger = None
if ledger_project:
    from osfi_mrm.frameworks.ledger import LakebaseLedger

    ledger = LakebaseLedger(project=ledger_project, branch="production", workspace_client=w)
    ledger.ensure_schema()


def complete(system: str, user: str) -> str:
    url = f"/serving-endpoints/{settings.llm_endpoint}/invocations"
    return response_text(w.api_client.do("POST", url, body=request_body(system, user)))


# COMMAND ----------

written, failed = [], {}
for guideline in todo:
    filename = f"{guideline}.pdf"
    try:
        pages, headings = corpus_pages(spark, settings.table("guideline_elements"), guideline)
        if ledger is not None:
            out = parse_idempotent(filename, pages, headings, controls, complete,
                                   settings.llm_endpoint, ledger, max_workers=4)
            doc, notes = out["document"], out["notes"]
            print(f"{guideline}: cached={out['cached']} model_calls={out['model_calls']}")
        else:
            doc, notes = parse_framework(filename, pages, controls, complete,
                                         generated_by=f"agent:{settings.llm_endpoint}",
                                         headings=headings, max_workers=4)
        doc = {**doc, **catalog_metadata(catalog.get(guideline))}
        if (catalog.get(guideline) or {}).get("source"):
            doc["source"] = {**doc["source"], "url": catalog[guideline]["source"]}
        validate_framework(doc, active_control_ids(controls))
    except ContractError as e:
        failed[guideline] = e.errors
        continue
    except Exception as e:  # noqa: BLE001 # one bad document must not stop the others
        failed[guideline] = [f"{type(e).__name__}: {e}"]
        continue
    fid = doc["framework_id"]
    (volume / NOTES / f"{fid}.txt").write_text("\n".join(notes) + "\n")
    (volume / MAPS / f"{fid}.yaml").write_text(
        yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=100))
    written.append(f"{fid} ({len(doc['requirements'])} requirements, {len(notes)} notes)")
print("written:", *written, sep="\n  ")
if failed:
    raise RuntimeError(f"no valid map produced for: {failed}")

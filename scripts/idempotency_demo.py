"""Why the framework parse agent must be idempotent: a live demonstration.

Run from a laptop with a Databricks CLI profile (OAuth; Databricks Apps do not accept the tokens
workspace notebooks and jobs use):

    uv run python scripts/idempotency_demo.py --profile <p> --warehouse <id> \\
        --catalog <catalog> --guideline US_Fed_SR-26-2_Revised-MRM-Guidance_2026

The guideline must be in the parsed corpus (guideline_elements, from the load-guidelines job).
Pages are read from it exactly as the parse job reads them, so this script, the job and the agent
compute the same content key and share one ledger entry.

1. Without idempotency the same input gives different maps (two direct parses).
2. With the agent: the first request is served once; a repeat with the same invocation id is
   returned by the runtime; a repeat with a new id is answered by the agent's ledger.
3. Concurrent duplicates converge on one map.
4. The ledger's audit shows every attempt and how many model calls each made or reused.
5. Changing an input (here, the control catalog) is the only way to get a new key.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import time
import uuid

import requests
from databricks.sdk import WorkspaceClient
from databricks.sdk.config import Config
from databricks.sdk.service.sql import StatementParameterListItem

from osfi_mrm.config import identifier
from osfi_mrm.frameworks.agent_client import invoke_parse_agent
from osfi_mrm.frameworks.contract import FRAMEWORK_ID, load_controls, with_automation
from osfi_mrm.frameworks.extract import ELEMENTS_SQL, group_elements
from osfi_mrm.frameworks.idempotent import content_key
from osfi_mrm.frameworks.parse import (
    MODEL_CALL_TIMEOUT_S,
    parse_framework,
    request_body,
    response_text,
)
from osfi_mrm.rules.pack import automated_controls


def warehouse_pages(w: WorkspaceClient, warehouse: str, table: str, guideline: str):
    """(pages, headings) of *guideline* from guideline_elements, grouped like the job does."""
    r = w.statement_execution.execute_statement(
        statement=ELEMENTS_SQL.format(table=table), warehouse_id=warehouse, wait_timeout="50s",
        parameters=[StatementParameterListItem(name="guideline", value=guideline)])
    while r.status.state.value in ("PENDING", "RUNNING"):
        time.sleep(3)
        r = w.statement_execution.get_statement(r.statement_id)
    if r.status.state.value != "SUCCEEDED":
        raise RuntimeError(f"ai_parse_document failed: {r.status.error}")
    rows = list(r.result.data_array or [])
    for n in range(1, r.manifest.total_chunk_count or 1):
        rows += w.statement_execution.get_statement_result_chunk_n(r.statement_id, n).data_array
    return group_elements((None if p is None else int(p), t, c) for p, t, c in rows)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--profile", required=True)
    ap.add_argument("--warehouse", required=True)
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--registry-schema", default="mrm_registry")
    ap.add_argument("--guideline", required=True, help="guideline key, e.g. "
                    "US_Fed_SR-26-2_Revised-MRM-Guidance_2026")
    ap.add_argument("--app", default="agent-bricks-osfi-fw-parser")
    ap.add_argument("--model", required=True, help="serving endpoint (no default model)")
    args = ap.parse_args()
    if not FRAMEWORK_ID.fullmatch(args.guideline):
        raise SystemExit("guideline must be a guideline key")
    table = (f"{identifier(args.catalog, 'catalog')}."
             f"{identifier(args.registry_schema, 'schema')}.guideline_elements")
    document = f"{args.guideline}.pdf"

    w = WorkspaceClient(config=Config(profile=args.profile,
                                      http_timeout_seconds=MODEL_CALL_TIMEOUT_S))
    controls = with_automation(load_controls(), automated_controls())
    pages, headings = warehouse_pages(w, args.warehouse, table, args.guideline)
    key = content_key(document, pages, headings, controls, args.model)
    print(f"{document}: {len(pages)} pages, {sum(map(len, headings.values()))} headings, "
          f"content key {key[:16]}…\n")

    def complete(system: str, user: str) -> str:
        url = f"/serving-endpoints/{args.model}/invocations"
        return response_text(w.api_client.do("POST", url, body=request_body(system, user)))

    print("1. Without idempotency: two direct parses of the same input")
    runs = [{r["id"]: frozenset(r["controls"]) for r in parse_framework(
        document, pages, controls, complete, "agent:direct", headings=headings,
        max_workers=4)[0]["requirements"]} for _ in range(2)]
    a, b = runs
    print(f"   requirements: {len(a)} vs {len(b)}; only in run 1: {sorted(set(a) - set(b))}; "
          f"only in run 2: {sorted(set(b) - set(a))}")
    print(f"   same requirement, different controls: "
          f"{sorted(i for i in set(a) & set(b) if a[i] != b[i])}\n")

    def timed(**kw):
        t = time.monotonic()
        out = invoke_parse_agent(w, args.app, document, pages, headings, controls,
                                 args.model, poll_s=2, **kw)
        return out, time.monotonic() - t

    print("2. With the agent")
    first, t1 = timed()
    again, t2 = timed()
    fresh, t3 = timed(invocation_id=str(uuid.uuid4()))
    for label, out, secs in (("first request", first, t1), ("same invocation id", again, t2),
                             ("new invocation id", fresh, t3)):
        print(f"   {label:<19} {secs:6.1f}s cached={out['cached']} "
              f"model_calls={out['model_calls']}")
    print(f"   identical maps: {first['document'] == again['document'] == fresh['document']}\n")

    print("3. Four concurrent duplicates (new ids)")
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        outs = list(pool.map(lambda _: timed(invocation_id=str(uuid.uuid4()))[0], range(4)))
    print(f"   distinct maps: {len({str(o['document']) for o in outs})}\n")

    print("4. Ledger audit")
    base = w.apps.get(args.app).url.rstrip("/")
    audit = requests.get(f"{base}/api/ledger/{first['content_key']}",
                         headers=w.config.authenticate(), timeout=60).json()
    for at in audit["attempts"]:
        print(f"   {at['at'][:19]} {at['outcome']:<9} made={at['model_calls_made']} "
              f"reused={at['model_calls_reused']}")

    edited = [dict(c) for c in controls]
    edited[0] = {**edited[0], "description": edited[0]["description"] + " (edited)"}
    print("\n5. A catalog edit changes the content key:",
          content_key(document, pages, headings, edited, args.model) != key)


if __name__ == "__main__":
    main()

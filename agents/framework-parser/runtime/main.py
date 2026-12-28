"""Serve the parse agent through Agent Bricks Runtime (DurableAgentServer).

The runtime gives request-level idempotency (a client-supplied invocation ``id`` returns the
stored invocation) and at-least-once crash recovery (``@app.recover`` replays the input). Replay
is only safe because the parse itself is idempotent: the Lakebase ledger returns the stored map,
or the stored model responses for chunks finished before the crash.
"""

from __future__ import annotations

import asyncio
import functools
import os

import uvicorn
from agent.handler import handle
from databricks.sdk import WorkspaceClient
from databricks.sdk.config import Config
from databricks_agentkit import (
    DurableAgentServer,
    InvocationContext,
    configure_tracing,
    start_trace,
)

from osfi_mrm.frameworks.ledger import LakebaseLedger
from osfi_mrm.frameworks.parse import MODEL_CALL_TIMEOUT_S, request_body, response_text

# No default model: the agent is an optional extra and refuses to start without one.
MODEL = (os.getenv("LLM_ENDPOINT") or "").strip()
if not MODEL:
    raise RuntimeError("LLM_ENDPOINT is not set; scripts/deploy_framework_agent.sh sets it.")
configure_tracing()  # no-op unless deploy bound an experiment ([tracing] in agent.toml)
_w = WorkspaceClient(config=Config(http_timeout_seconds=MODEL_CALL_TIMEOUT_S))


@functools.cache
def ledger() -> LakebaseLedger:
    """Connect on first use: the app starts before its ledger resource is attached (first
    deploy), and a suspended Lakebase compute is only woken when there is work."""
    store = LakebaseLedger(workspace_client=_w)
    store.ensure_schema()
    return store


def call_model(system: str, user: str) -> str:
    url = f"/serving-endpoints/{MODEL}/invocations"
    return response_text(_w.api_client.do("POST", url, body=request_body(system, user)))


async def _run(input, context: InvocationContext) -> dict:
    await context.emit({"type": "status", "message": f"parsing (attempt {context.attempt})"})
    summary = {"filename": (input or {}).get("filename"),
               "pages": len((input or {}).get("pages") or []), "attempt": context.attempt}
    with start_trace("parse_framework", inputs=summary, session_id=context.session_id) as span:
        result = await asyncio.to_thread(lambda: handle(
            input, call_model=call_model, model=MODEL, ledger=ledger(),
            invocation_id=context.invocation_id, attempt=context.attempt))
        if span is not None:
            span.set_outputs({"content_key": result["content_key"], "cached": result["cached"],
                              "model_calls": result["model_calls"],
                              "requirements": len(result["document"]["requirements"])})
    await context.emit({"type": "status", "message": "served from ledger" if result["cached"]
                        else f"computed with {result['model_calls']['made']} model calls"})
    return result


app = DurableAgentServer()
app.invoke(_run)
app.recover(_run)  # safe to replay: the parse is idempotent


@app.get("/api/ledger/{content_key}")
def ledger_attempts(content_key: str) -> dict:
    """Read-only audit of every attempt for one document (DurableAgentServer is FastAPI)."""
    return {"content_key": content_key, "attempts": ledger().attempts(content_key)}


def main() -> None:
    uvicorn.run("runtime.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))

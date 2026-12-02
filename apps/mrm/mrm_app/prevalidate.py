"""On-demand pre-validation, streamed to the browser as Server-Sent Events.

Everything the run needs is read up front in the request thread, as the signed-in user: the
model's evidence and documentation, and the chosen guideline's table of contents and section text.
The shared engine (``mrm_agent``) then runs in a worker thread; its progress events and the final
result are pumped through a queue to the SSE response. Foundation-model calls also run as the user.

On-demand results are not persisted. The pre-validate job stores results for the evidence pack.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
from collections.abc import Callable, Iterator

from mrm_agent.engine import run_prevalidation
from mrm_agent.retry import with_retries
from mrm_agent.submission import build_submission, decode_documentation

from mrm_app import queries
from mrm_app.services import RegistryReader

logger = logging.getLogger("mrm_app")
HEARTBEAT_S = 10.0
_END = object()


class PrevalidateError(Exception):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def load_inputs(reader: RegistryReader, model_key: str, guideline: str) -> dict:
    """Submission + guideline text for one run. Raises PrevalidateError for 404s."""
    inv = reader.run(queries.MODEL_INVENTORY, model_key=model_key)
    if not inv:
        raise PrevalidateError("Model not found in the registry", 404)
    toc, available = reader.optional(queries.GUIDELINE_TOC, guideline=guideline)
    if not available or not toc:
        raise PrevalidateError("This guideline is not loaded. Run the load guidelines job.", 404)
    texts: dict[int, list[dict]] = {}
    for r in reader.run(queries.GUIDELINE_TEXT, guideline=guideline):
        texts.setdefault(int(r["section_id"]), []).append(
            {"element_id": int(r["element_id"]), "content": r["content"]})
    docs, _ = reader.optional(queries.MODEL_DOCUMENTATION, model_key=model_key)
    signoffs, _ = reader.optional(queries.MODEL_SIGNOFFS, model_key=model_key)
    evidence = {
        "inventory": inv[0],
        "edges": reader.run(queries.MODEL_LINEAGE, model_key=model_key),
        "snapshots": reader.run(queries.MODEL_MONITORING, model_key=model_key),
        "findings": reader.run(queries.MODEL_FINDINGS_FOR_AGENT, model_key=model_key),
        "signoffs": signoffs,
    }
    return {
        "toc": [{"section_id": int(r["section_id"]), "section_title": r["section_title"]}
                for r in toc],
        "texts": texts,
        "submission": build_submission(evidence, decode_documentation(docs[0] if docs else None)),
    }


def serving_complete(client, endpoint: str) -> Callable[[list[dict]], str]:
    """``complete(messages)`` over a chat serving endpoint, as the signed-in user."""
    from databricks.sdk.service.serving import ChatMessage, ChatMessageRole

    def call(messages: list[dict]) -> str:
        resp = client.serving_endpoints.query(
            name=endpoint,
            messages=[ChatMessage(role=ChatMessageRole(m["role"]), content=m["content"])
                      for m in messages],
            max_tokens=8000, temperature=0.0)
        return resp.choices[0].message.content if resp.choices else ""

    return with_retries(call)


def stream(inputs: dict, complete: Callable[[list[dict]], str], guideline: str,
           heartbeat_s: float = HEARTBEAT_S) -> Iterator[str]:
    """SSE frames: ``start``, engine events (``plan``, ``domain_started``, ``domain_finished``,
    ``summarizing``, ``finished``), then ``result`` (or ``error``)."""
    q: queue.Queue = queue.Queue()

    def work():
        try:
            result = run_prevalidation(
                complete, guideline=guideline, toc=inputs["toc"],
                read_section=lambda sid: inputs["texts"].get(int(sid), []),
                submission=inputs["submission"], on_event=q.put)
            q.put({"type": "_result", "result": result})
        except Exception:  # detail stays in the server log
            logger.exception("On-demand pre-validation failed")
            q.put({"type": "_error"})
        finally:
            q.put(_END)

    yield sse("start", {"guideline": guideline, "sections": len(inputs["toc"])})
    threading.Thread(target=work, name="prevalidate", daemon=True).start()
    while True:
        try:
            item = q.get(timeout=heartbeat_s)
        except queue.Empty:
            yield ": keep-alive\n\n"
            continue
        if item is _END:
            return
        kind = item.get("type")
        if kind == "_result":
            yield sse("result", item["result"])
        elif kind == "_error":
            yield sse("error", {"message": "The pre-validation failed. See the app logs."})
        else:
            yield sse(kind, item)

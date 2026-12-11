"""Call the deployed parse agent (Agent Bricks Runtime app) idempotently.

The invocation id is derived from the content key, so submitting the same document twice, or
retrying after a timeout, reaches the same invocation instead of starting a second parse.
"""

from __future__ import annotations

import time

from osfi_mrm.frameworks.idempotent import content_key, invocation_id_for
from osfi_mrm.frameworks.parse import Headings, Pages

MAX_LADDER = 50  # bound on retry ids stepped through, including earlier runs' failures


def invoke_parse_agent(w, app_name: str, filename: str, pages: Pages, headings: Headings,
                       controls: list[dict], model: str, *, timeout_s: int = 3600,
                       poll_s: float = 5.0, session=None, invocation_id: str | None = None,
                       max_retries: int = 2) -> dict:
    """Submit a background invocation and wait for its output (the agent's parse result).

    A failed invocation is retried up to *max_retries* times under the next deterministic id
    (``invocation_id_for(key, n)``); finished model calls are reused from the agent's ledger.
    Ids whose stored run already failed (an earlier client's attempts) are stepped past without
    counting against *max_retries*.
    *invocation_id* overrides the first id; only the idempotency demo needs that, to show the
    agent's ledger de-duplicating requests the runtime cannot recognize as repeats.
    """
    import requests

    http = session or requests.Session()
    base = w.apps.get(app_name).url.rstrip("/")
    key = content_key(filename, pages, headings, controls, model)
    payload = {"filename": filename, "pages": [list(p) for p in pages],
               "headings": {str(k): v for k, v in headings.items()},
               # The agent applies the same automation flags, so it computes the same key.
               "automated": sorted(c["id"] for c in controls if c.get("automated"))}
    errors: list[str] = []
    ran = 0
    for retry in range(MAX_LADDER):
        inv = invocation_id if (invocation_id and retry == 0) else invocation_id_for(key, retry)
        state, fresh = _run(http, w, base, {"id": inv, "session_id": key[:64],
                                            "background": True, "input": payload},
                            timeout_s, poll_s)
        if state.get("status") == "completed":
            return state["output"]
        if not fresh:  # an earlier run's stored failure: step past it, it costs no retry
            continue
        ran += 1
        errors.append(f"{inv}: {state.get('error')}")
        if ran > max_retries:
            break
    raise RuntimeError("parse agent failed: " + ("; ".join(errors) or "no attempt ran"))


def _run(http, w, base: str, body: dict, timeout_s: int, poll_s: float) -> tuple[dict, bool]:
    """POST one invocation (or re-attach to it) and poll until it completes or fails.

    Returns (final state, fresh): *fresh* is False when the id already held a finished run.
    """
    resp = http.post(f"{base}/api/invocations", json=body, headers=w.config.authenticate(),
                     timeout=120)
    resp.raise_for_status()
    fresh = resp.json().get("status") not in ("completed", "failed")
    status_url = f"{base}/api/invocations/{body['id']}"
    deadline = time.monotonic() + timeout_s
    rereads = 0
    while True:
        state = resp.json()
        # The runtime can report "completed" a moment before the output is readable; re-read.
        if state.get("status") == "completed" and "output" not in state and rereads < 10:
            rereads += 1
        elif state.get("status") in ("completed", "failed"):
            if state.get("status") == "completed" and "output" not in state:
                raise RuntimeError(f"parse agent invocation {body['id']} completed without output")
            return state, fresh
        if time.monotonic() > deadline:
            raise TimeoutError(f"parse agent invocation {body['id']} still {state.get('status')}")
        time.sleep(poll_s)
        resp = http.get(status_url, headers=w.config.authenticate(), timeout=60)
        resp.raise_for_status()

"""The parse agent: validate the request, then run the idempotent parse.

Framework-independent and runtime-independent, so it is tested without a server.

Request (``input`` of an Agent Bricks invocation)::

    {"filename": "US_Fed_SR-26-2_Revised-MRM-Guidance_2026.pdf",
     "pages": [[1, "page text"], ...],
     "headings": {"1": ["I. INTRODUCTION"], ...},
     "automated": ["governance.inventory", ...]}

``automated`` lists the control ids the caller's rule packs evidence (``with_automation``); the
agent marks them in its prompt exactly as the parse job does, so both compute the same content key.

Response: ``osfi_mrm.frameworks.idempotent.parse_idempotent``'s result (the framework map under
``document``, the agent's review notes, whether it was served from the ledger, model-call counts).
"""

from __future__ import annotations

from collections.abc import Callable

from osfi_mrm.frameworks.contract import active_control_ids, load_controls, with_automation
from osfi_mrm.frameworks.idempotent import Ledger, parse_idempotent

MAX_PAGES = 2000


class BadRequest(ValueError):
    pass


def parse_request(payload) -> tuple[str, list[tuple[int, str]], dict[int, list[str]], set[str]]:
    if not isinstance(payload, dict):
        raise BadRequest("input must be an object with filename, pages and optional headings")
    filename = payload.get("filename")
    pages = payload.get("pages")
    if not isinstance(filename, str) or not filename.strip():
        raise BadRequest("filename is required")
    if not isinstance(pages, list) or not pages or len(pages) > MAX_PAGES:
        raise BadRequest(f"pages must be a non-empty list of [page_number, text] (<= {MAX_PAGES})")
    try:
        parsed = [(int(n), str(t)) for n, t in pages]
        headings = {int(k): [str(h) for h in v]
                    for k, v in (payload.get("headings") or {}).items()}
    except (TypeError, ValueError) as e:
        raise BadRequest(f"malformed pages or headings: {e}") from e
    automated = payload.get("automated") or []
    if not isinstance(automated, list) or not all(isinstance(c, str) for c in automated):
        raise BadRequest("automated must be a list of control ids")
    unknown = sorted(set(automated) - active_control_ids(load_controls()))
    if unknown:
        raise BadRequest(f"automated names unknown control ids: {unknown}")
    return filename.strip(), parsed, headings, set(automated)


def handle(payload, *, call_model: Callable[[str, str], str], model: str, ledger: Ledger,
           invocation_id: str | None = None, attempt: int | None = None) -> dict:
    filename, pages, headings, automated = parse_request(payload)
    controls = with_automation(load_controls(), automated)
    return parse_idempotent(filename, pages, headings, controls, call_model, model, ledger,
                            invocation_id=invocation_id, attempt=attempt)

"""Ask MRM: Genie over the registry tables, as the signed-in user.

The setup job creates the Genie space (it needs the tables first) and records its id on the
registry schema as the property ``osfi_mrm.genie_space_id``. The app resolves it lazily and caches
it for the process once found, so a space created after the app started is picked up without a
restart.
"""

from __future__ import annotations

import logging
import re
import threading
from datetime import timedelta

from mrm_app import queries

logger = logging.getLogger("mrm_app")

GENIE_SPACE_PROPERTY = "osfi_mrm.genie_space_id"
_SPACE_ID = re.compile(r"^[0-9A-Za-z-]{8,64}$")
_PROP_PAIR = re.compile(r"\(\s*([^,()]+?)\s*,\s*([^()]*?)\s*\)")
MAX_ROWS = 200
TIMEOUT = timedelta(seconds=110)


class GenieNotConfigured(RuntimeError):
    pass


def _parse_properties(text: str) -> dict:
    return {k: v for k, v in _PROP_PAIR.findall(text or "")}


class SpaceResolver:
    def __init__(self):
        self._lock = threading.Lock()
        self._space_id: str | None = None

    def resolve(self, client, executor, catalog: str, schema: str) -> str | None:
        if self._space_id:
            return self._space_id
        space_id = None
        try:
            props = client.schemas.get(f"{catalog}.{schema}").properties or {}
            space_id = props.get(GENIE_SPACE_PROPERTY)
        except Exception as e:  # noqa: BLE001 # scope-gated UC API: fall back to SQL
            logger.info("schemas.get unavailable (%s); reading the property with SQL",
                        type(e).__name__)
            try:
                rows = executor.run(queries.DESCRIBE_SCHEMA, {"catalog": catalog, "schema": schema})
                for r in rows:
                    values = list(r.values())
                    if values and str(values[0]).strip().lower() == "properties":
                        space_id = _parse_properties(str(values[1])).get(GENIE_SPACE_PROPERTY)
            except Exception as e2:  # noqa: BLE001
                logger.warning("Could not read the Genie space property: %s", type(e2).__name__)
        if space_id and _SPACE_ID.fullmatch(space_id):
            with self._lock:
                self._space_id = space_id
            return space_id
        return None


def _enum(v):
    return getattr(v, "value", v)


def ask(client, space_id: str, question: str, conversation_id: str | None = None) -> dict:
    """Send *question* to Genie and shape the reply (text, SQL, a bounded result table)."""
    genie = client.genie
    if conversation_id:
        msg = genie.create_message_and_wait(space_id, conversation_id, question, timeout=TIMEOUT)
    else:
        msg = genie.start_conversation_and_wait(space_id, question, timeout=TIMEOUT)
    out = {
        "conversation_id": msg.conversation_id,
        "message_id": msg.message_id or msg.id,
        "status": _enum(msg.status),
        "text": [], "sql": None, "description": None,
        "columns": [], "rows": [], "truncated": False, "suggested_questions": [],
    }
    for att in msg.attachments or []:
        if att.text and att.text.content:
            out["text"].append(att.text.content)
        if att.suggested_questions and getattr(att.suggested_questions, "questions", None):
            out["suggested_questions"].extend(att.suggested_questions.questions)
        if att.query:
            out["sql"] = att.query.query
            out["description"] = att.query.description
            try:
                res = genie.get_message_attachment_query_result(
                    space_id, msg.conversation_id, out["message_id"], att.attachment_id
                )
                cols, rows = _table(res.statement_response)
                out["columns"], out["rows"] = cols, rows[:MAX_ROWS]
                out["truncated"] = len(rows) > MAX_ROWS
            except Exception as e:  # noqa: BLE001 # the answer text still stands
                logger.warning("Genie result fetch failed: %s", type(e).__name__)
    if msg.error and not out["text"]:
        out["text"].append("Genie could not answer this question.")
    return out


def _table(sr) -> tuple[list[str], list[list]]:
    if sr is None or sr.manifest is None or sr.manifest.schema is None:
        return [], []
    cols = [c.name for c in sr.manifest.schema.columns or []]
    rows = (sr.result.data_array or []) if sr.result else []
    return cols, rows

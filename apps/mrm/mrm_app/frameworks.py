"""Frameworks: per-framework readiness, and attesting a documentary control for a model.

Evidence is held per model and universal control (``control_status``), so one attestation answers
every framework whose requirements map to that control. An attestation is append-only; the latest
unexpired one per model and control counts. Like a sign-off decision, it is checked as the
signed-in user and written by the app's service principal, attributed to the verified caller.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid

from mrm_app import queries
from mrm_app.signoff import URI, Caller, SignoffError, _same, _text

STATUSES = ("met", "not_met", "not_applicable")
ALL_MODELS = "*"
FRAMEWORK_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,120}")


def summary(reader, model_key: str = "") -> dict:
    rows, available = reader.optional(queries.FRAMEWORKS)
    if not available:
        return {"available": False, "frameworks": []}
    counts: dict[str, dict[str, int]] = {}
    for r in reader.run(queries.FRAMEWORK_STATUS_COUNTS, model_key=model_key or ""):
        counts.setdefault(r["framework_id"], {})[r["status"]] = int(r["n"])
    for f in rows:
        f["status"] = counts.get(f["framework_id"], {})
    return {"available": True, "frameworks": rows}


def framework(reader, framework_id: str, model_key: str = "") -> dict | None:
    if not FRAMEWORK_ID.fullmatch(framework_id or ""):
        return None
    head = [f for f in reader.run(queries.FRAMEWORKS) if f["framework_id"] == framework_id]
    if not head:
        return None
    reqs = reader.run(queries.FRAMEWORK_REQUIREMENTS, framework_id=framework_id,
                      model_key=model_key or "")
    return {**head[0], "model_key": model_key or None, "requirements": reqs}


def model_controls(reader, model_key: str) -> dict:
    rows, available = reader.optional(queries.MODEL_CONTROL_STATUS, model_key=model_key)
    return {"available": available, "controls": rows}


def record_attestation(reader, writer, caller: Caller, body: dict,
                       today: dt.date | None = None) -> dict:
    """Append one attestation for (model, control): checked as the caller (*reader*), written
    with the app's credentials (*writer*), ``attested_by`` = the verified caller.

    ``met`` needs an evidence link (a UC volume path or an https URL), because an auditor will
    ask for it. Independence: the model owner and developer cannot attest their own model.
    ``model_key`` ``*`` attests an institution-wide control (an MRM policy, defined roles) for
    every model at once.
    """
    if not isinstance(body, dict):
        raise SignoffError("the request body must be a JSON object")
    today = today or dt.datetime.now(dt.UTC).date()
    model_key = _text(body, "model_key", required=True, limit=512)
    control_id = _text(body, "control_id", required=True, limit=80)
    status = body.get("status")
    if status not in STATUSES:
        raise SignoffError(f"status must be one of {', '.join(STATUSES)}")
    note = _text(body, "note", required=True)
    evidence_uri = _text(body, "evidence_uri") or ""
    if evidence_uri and not URI.fullmatch(evidence_uri):
        raise SignoffError("evidence_uri must be a /Volumes/ path or an https:// URL")
    if status == "met" and not evidence_uri:
        raise SignoffError("An attestation that a control is met needs an evidence link.")
    valid_until = _text(body, "valid_until", limit=10) or ""
    if valid_until:
        try:
            if dt.date.fromisoformat(valid_until) < today:
                raise SignoffError("valid_until is in the past")
        except ValueError as e:
            raise SignoffError("valid_until must be YYYY-MM-DD") from e
    if model_key == ALL_MODELS:
        rows, available = reader.optional(queries.CONTROL_KNOWN, control_id=control_id)
        target = {**(rows[0] if rows else {}), "model_key": ALL_MODELS}
    else:
        rows, available = reader.optional(queries.ATTESTATION_TARGET, model_key=model_key,
                                          control_id=control_id)
        target = rows[0] if rows else None
    if not available:
        raise SignoffError("The framework tables are not set up yet. Run the setup job.", 404)
    if not target:
        raise SignoffError("Unknown model", 404)
    if not int(target.get("control_known") or 0):
        raise SignoffError("Unknown control", 404)
    me = caller.name
    for who, label in ((target.get("model_owner"), "model owner"),
                       (target.get("developer"), "model developer")):
        if _same(me, who):
            raise SignoffError(f"Independence: the {label} cannot attest their own model; "
                               "another person reviews the evidence.", 403)
    version = (target.get("model_version") if body.get("this_version_only")
               and model_key != ALL_MODELS else None)
    attestation_id = str(uuid.uuid4())
    writer.run(queries.INSERT_ATTESTATION, attestation_id=attestation_id, model_key=model_key,
               model_version=version or "", control_id=control_id, status=status,
               evidence_uri=evidence_uri, note=note, valid_until=valid_until,
               attested_by=me, identity_source=caller.source)
    return {"attestation_id": attestation_id, "model_key": model_key, "control_id": control_id,
            "status": status, "attested_by": me, "model_version": version}

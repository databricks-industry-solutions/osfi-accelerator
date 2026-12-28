"""Record a sign-off decision (E-23 Principle 3.4): the app's registry writes.

The write follows the contract in ``docs/signoff.md`` (sign-off data contract 0.3):

- **Checked as the caller, written by the app (rule 6: one point of modification).** Every read,
  authorization and independence check runs with the caller's own token (``reader``). Only after
  they pass does the insert run with the app's service principal (``writer``), the one identity
  holding ``MODIFY`` on the sign-off tables (``registry.setup.APP_WRITE_TABLES``). ``decided_by`` (and
  ``met_by``) is the caller from the app proxy's ``X-Forwarded-Email`` header, accepted only when
  it matches ``current_user()`` on the caller's token (:func:`verify_caller`), and recorded with
  ``identity_source = 'app_proxy_header'``. The request body cannot set it.
- **Separation of duties.** Review is independent from development (E-23 3.4): a reviewer or
  approver may not be the model owner or the model developer, and the approver of a version may
  not be the person who reviewed it. An approval (``approve`` or ``condition``) needs a reviewer
  recommendation of ``approve`` or ``condition`` for the same version first.
- **The approval decision E-23 describes.** An approver's approval affirms the risk rating *and*
  the residual risk assessment, and a model approved despite weaknesses carries compensating
  mitigants (``conditions``) or a stakeholder justification.
- **Append only.** Decisions, conditions and mark-met records are inserted, never updated or
  deleted (the tables are ``delta.appendOnly``). Correct one by adding another.
- **Evidence captured.** The open findings and the rule-pack version are stored with the decision.
- **Bound to evidence.** ``evidence_hash`` is the version's current hash in ``evidence_packs``,
  read at decision time (a decision made on a pack that has since changed is refused); an
  approver's conditions are also written to ``signoff_conditions`` with an owner and a due date;
  ``source_system`` is ``mrm_app``.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import uuid
from dataclasses import dataclass

from mrm_app import queries

# reviewer: independent review; approver: the approval; security: the pre-deployment security
# and operational-risk attestation (OSFI B-13, E-21) for a served model.
ROLES = ("reviewer", "approver", "security")
DECISIONS = ("approve", "condition", "reject")
RESIDUAL = ("low", "medium", "high")
MAX_TEXT = 4000
MAX_ITEM = 500
MAX_ITEMS = 20
URI = re.compile(r"(/Volumes/|https://)[^\s]{1,990}")
HASH = re.compile(r"[0-9a-f]{64}")


class SignoffError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _text(body: dict, key: str, required: bool = False, limit: int = MAX_TEXT) -> str | None:
    v = body.get(key)
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise SignoffError(f"{key} is required")
        return None
    if not isinstance(v, str):
        raise SignoffError(f"{key} must be a string")
    v = v.strip()
    if len(v) > limit:
        raise SignoffError(f"{key} is longer than {limit} characters")
    return v


def _items(body: dict, key: str) -> list[str]:
    v = body.get(key)
    if v in (None, ""):
        return []
    if isinstance(v, str):
        v = v.splitlines()
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise SignoffError(f"{key} must be a list of strings")
    out = [x.strip() for x in v if x.strip()]
    if len(out) > MAX_ITEMS:
        raise SignoffError(f"{key} has more than {MAX_ITEMS} items")
    if any(len(x) > MAX_ITEM for x in out):
        raise SignoffError(f"each {key} item must be at most {MAX_ITEM} characters")
    return out


def _conditions(body: dict, today: dt.date) -> list[dict]:
    """``conditions`` as rows: each a string or ``{description, owner, due_date}``. A string, or an
    object without them, takes ``condition_owner`` / ``condition_due_date`` from the body."""
    v = body.get("conditions")
    if v in (None, ""):
        return []
    if isinstance(v, str):
        v = v.splitlines()
    if not isinstance(v, list) or len(v) > MAX_ITEMS:
        raise SignoffError(f"conditions must be a list of at most {MAX_ITEMS} items")
    owner = _text(body, "condition_owner", limit=256)
    due = _review_date(body, today, "condition_due_date")
    rows = []
    for x in v:
        item = {"description": x} if isinstance(x, str) else x
        if not isinstance(item, dict) or not isinstance(item.get("description"), str):
            raise SignoffError("each condition must be a string or an object with a description")
        desc = item["description"].strip()
        if not desc:
            continue
        if len(desc) > MAX_ITEM:
            raise SignoffError(f"each conditions item must be at most {MAX_ITEM} characters")
        rows.append({"description": desc,
                     "owner": _text(item, "owner", limit=256) or owner,
                     "due_date": _review_date(item, today, "due_date") or due})
    return rows


def _review_date(body: dict, today: dt.date, key: str = "next_review_date") -> dt.date | None:
    v = _text(body, key, limit=10)
    if v is None:
        return None
    try:
        d = dt.date.fromisoformat(v)
    except ValueError as e:
        raise SignoffError(f"{key} must be YYYY-MM-DD") from e
    if d <= today:
        raise SignoffError(f"{key} must be in the future")
    return d


def _same(a: str | None, b: str | None) -> bool:
    return bool(a and b) and a.strip().lower() == b.strip().lower()


def details_of(inv: dict) -> dict:
    """The inventory row's ``details`` (VARIANT, read as JSON text) as a dict."""
    details = inv.get("details")
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except ValueError:
            details = None
    return details if isinstance(details, dict) else {}


def tier_policy_for(policies: list[dict], tier: str | None) -> dict | None:
    """The tier_policy row for *tier* (case-insensitive), or None."""
    if not tier:
        return None
    return next((p for p in policies if str(p.get("tier", "")).lower() == str(tier).lower()), None)


def _me(reader) -> str:
    me = (reader.run(queries.WHOAMI) or [{}])[0].get("user")
    if not me:
        raise SignoffError("Could not resolve the signed-in user", 403)
    return me


PROXY_HEADER_SOURCE = "app_proxy_header"


@dataclass(frozen=True)
class Caller:
    """Who is deciding: ``name`` is written as ``decided_by`` / ``met_by``, ``source`` as
    ``identity_source``."""

    name: str
    source: str


def verify_caller(reader, proxy: str | None, ambient: bool = False) -> Caller:
    """The caller of a write, from the proxy header, checked against the caller's own token.

    *proxy* is the identity the Databricks Apps proxy supplies (``X-Forwarded-Email``). It must be
    present (401) and equal ``current_user()`` on the caller's token, case-insensitively (403).
    *ambient* is local development without a proxy or forwarded token: reads and writes then use
    the same ambient credentials, so ``current_user()`` is the writer and is recorded as such.
    """
    if not proxy:
        if ambient:
            return Caller(_me(reader), "current_user")
        raise SignoffError("No proxy identity (X-Forwarded-Email). Open the app through "
                           "Databricks Apps.", 401)
    me = _me(reader)
    if not _same(proxy, me):
        raise SignoffError("The proxy identity does not match the signed-in user.", 403)
    return Caller(proxy.strip(), PROXY_HEADER_SOURCE)


def _require_member(reader, group: str | None, message: str) -> None:
    """Approval authority, checked natively as the user (is_account_group_member)."""
    if group:
        rows = reader.run(queries.IS_GROUP_MEMBER, group_name=group)
        if not (rows and rows[0].get("member")):
            raise SignoffError(message, 403)


def record_exemption(reader, writer, caller: Caller, body: dict) -> dict:
    """Approve a negligible-risk exemption (E-23 2.2) for a model listed in ``coverage_gaps``.

    An approver decision with ``decision = 'exempt'``, checked as the caller and written by the
    app, append only; the model owner cannot exempt their own model. The tier policy for ``negligible`` (if
    the pack has one) sets the approver group. Pair it with the native ``mrm_exclude`` tag.
    """
    if not isinstance(body, dict):
        raise SignoffError("the request body must be a JSON object")
    name = _text(body, "model_name", required=True, limit=512)
    rationale = _text(body, "rationale", required=True)
    rows, available = reader.optional(queries.COVERAGE_ITEM, model_name=name)
    if not available:
        raise SignoffError("The coverage report is not set up yet. Run the refresh job.", 404)
    if not rows:
        raise SignoffError("Only a model in the 'Not in the inventory' list can be exempted.", 404)
    item = rows[0]
    me = caller.name
    if _same(me, item.get("owner")):
        raise SignoffError("Separation of duties: the model owner cannot exempt their own model.",
                           403)
    policies, _ = reader.optional(queries.TIER_POLICY)
    group = (tier_policy_for(policies, "negligible") or {}).get("approver_group")
    _require_member(reader, group, f"Approval authority: exemptions need an approver in '{group}'.")
    decision_id = str(uuid.uuid4())
    writer.run(queries.INSERT_EXEMPTION, decision_id=decision_id, model_name=name,
               rationale=rationale, reason=json.dumps({"coverage_reason": item.get("reason")}),
               decided_by=me, identity_source=caller.source)
    return {"decision_id": decision_id, "model_name": name, "decided_by": me,
            "decision": "exempt"}


def record_remediation(reader, writer, caller: Caller, body: dict,
                       today: dt.date | None = None) -> dict:
    """Record a remediation plan for an exceeded appetite limit (E-23 2.2): a committee decision
    'remediate' with the plan and a due date, checked as the caller and written by the app,
    append-only. A limit set to
    block stops blocking once a plan is recorded after the breach started."""
    if not isinstance(body, dict):
        raise SignoffError("the request body must be a JSON object")
    limit_id = _text(body, "limit_id", required=True, limit=64)
    plan = _text(body, "plan", required=True)
    due = _review_date(body, today or dt.datetime.now(dt.UTC).date(), "due_date")
    if due is None:
        raise SignoffError("due_date is required (YYYY-MM-DD, in the future)")
    rows, available = reader.optional(queries.APPETITE_LIMIT, limit_id=limit_id)
    if not available or not rows:
        raise SignoffError("Unknown appetite limit. Run the refresh job.", 404)
    if rows[0].get("status") != "breach":
        raise SignoffError("This limit is within appetite: there is nothing to remediate.", 409)
    me = caller.name
    group = rows[0].get("committee_group")
    _require_member(reader, group, f"Only members of '{group}' can record a remediation plan.")
    decision_id = str(uuid.uuid4())
    writer.run(queries.INSERT_REMEDIATION, decision_id=decision_id, limit_id=limit_id, plan=plan,
               due_date=due.isoformat(), decided_by=me, identity_source=caller.source)
    return {"decision_id": decision_id, "limit_id": limit_id, "decided_by": me,
            "due_date": due.isoformat()}


PERIOD = re.compile(r"[0-9A-Za-z][0-9A-Za-z _.-]{1,31}")


def record_board_report(reader, writer, caller: Caller, body: dict) -> dict:
    """Record the committee's approval of a board pack (E-23 1.1, 1.2): one decision with the
    period, a link to the approved pack and its summary, checked as the caller and written by
    the app, append-only.
    The appetite statement's committee_group, when set, decides who may approve."""
    if not isinstance(body, dict):
        raise SignoffError("the request body must be a JSON object")
    period = _text(body, "period", required=True, limit=32)
    if not PERIOD.fullmatch(period):
        raise SignoffError("period must be a short label such as 2026-Q4")
    uri = _text(body, "uri", required=True, limit=1000)
    if not URI.fullmatch(uri):
        raise SignoffError("uri must be a /Volumes/ path or an https:// link to the approved pack")
    summary = _text(body, "summary", required=True)
    me = caller.name
    rows, _ = reader.optional(queries.COMMITTEE_GROUP)
    group = (rows[0] if rows else {}).get("committee_group")
    _require_member(reader, group, f"Only members of '{group}' can approve the board pack.")
    decision_id = str(uuid.uuid4())
    writer.run(queries.INSERT_BOARD_REPORT, decision_id=decision_id, period=period, uri=uri,
               summary=summary, decided_by=me, identity_source=caller.source)
    return {"decision_id": decision_id, "period": period, "decided_by": me}


def _check_security(reader, d: dict, details: dict, history: list[dict]) -> None:
    """tier_policy.security_attestation = block: a served version needs a security attestation
    (role security, approve or condition) before it can be approved (OSFI B-13, E-21)."""
    policies, _ = reader.optional(queries.TIER_POLICY)
    policy = tier_policy_for(policies, details.get("risk_tier")) or {}
    if policy.get("security_attestation") != "block":
        return
    attested = any(h.get("role") == "security" and h.get("decision") in ("approve", "condition")
                   and (h.get("model_version") or None) == d["model_version"] for h in history)
    if not attested:
        raise SignoffError(f"A {policy.get('tier')} served model needs a security attestation for "
                           "this version first (role: security; OSFI B-13, E-21).", 409)


def _check_tier_policy(reader, d: dict, inv: dict, today: dt.date | None) -> None:
    """E-23 2.3: the risk tier sets the approval authority and the maximum review interval."""
    policies, _ = reader.optional(queries.TIER_POLICY)
    policy = tier_policy_for(policies, details_of(inv).get("risk_tier"))
    if not policy:
        return
    group = policy.get(f"{d['role']}_group")
    _require_member(reader, group, f"Approval authority: a {policy['tier']} model needs a "
                                   f"{d['role']} in the group '{group}' (E-23 2.3).")
    days = policy.get("review_interval_days")
    if days and d["next_review_date"]:
        today = today or dt.datetime.now(dt.UTC).date()
        latest = today + dt.timedelta(days=int(days))
        if d["next_review_date"] > latest:
            raise SignoffError(f"A {policy['tier']} model must be reviewed at least every {days} "
                               f"days: set the next review date on or before {latest} (E-23 2.3).")


def validate(body: dict, today: dt.date | None = None) -> dict:
    """Shape-check a request body. Pure, so it is unit tested without a warehouse."""
    if not isinstance(body, dict):
        raise SignoffError("the request body must be a JSON object")
    today = today or dt.datetime.now(dt.UTC).date()
    role = body.get("role")
    if role not in ROLES:
        raise SignoffError(f"role must be one of {', '.join(ROLES)}")
    decision = body.get("decision")
    if decision not in DECISIONS:
        raise SignoffError(f"decision must be one of {', '.join(DECISIONS)}")
    d = {
        "model_key": _text(body, "model_key", required=True, limit=512),
        # None for a versionless (metadata-only, e.g. vendor) model.
        "model_version": _text(body, "model_version", limit=64),
        "role": role,
        "decision": decision,
        "rationale": _text(body, "rationale", required=True),
        "condition_rows": _conditions(body, today),
        "approved_uses": _items(body, "approved_uses"),
        "limitations": _items(body, "limitations"),
        "risk_rating": _text(body, "risk_rating", limit=64),
        "evidence_pack_uri": _text(body, "evidence_pack_uri", limit=1000),
        "next_review_date": _review_date(body, today),
        "residual_risk": _text(body, "residual_risk", limit=16),
        "justification": _text(body, "justification"),
        # submitted_by is never taken from the body: record() resolves it from the latest
        # review request for the version (signoff_submissions).
        "evidence_hash": _text(body, "evidence_hash", limit=64),
    }
    d["conditions"] = [c["description"] for c in d["condition_rows"]]
    if d["evidence_hash"] is not None:
        d["evidence_hash"] = d["evidence_hash"].lower()
        if not HASH.fullmatch(d["evidence_hash"]):
            raise SignoffError("evidence_hash must be a sha256 hex digest (64 characters)")
    if d["residual_risk"] is not None:
        d["residual_risk"] = d["residual_risk"].lower()
        if d["residual_risk"] not in RESIDUAL:
            raise SignoffError(f"residual_risk must be one of {', '.join(RESIDUAL)}")
    if decision == "condition" and not (d["conditions"] or d["justification"]):
        raise SignoffError("a 'condition' decision needs a compensating mitigant (conditions) or "
                           "a justification for using the model with known limitations")
    if d["evidence_pack_uri"] and not URI.fullmatch(d["evidence_pack_uri"]):
        raise SignoffError("evidence_pack_uri must be a /Volumes/ path or an https:// URL")
    if role == "approver" and decision == "condition":
        # Contract rule 3 "complete conditions": every condition has an accountable owner and a due
        # date. E-23 also allows a justification alone (approved with known limitations).
        for c in d["condition_rows"]:
            if not (c["owner"] and c["due_date"]):
                raise SignoffError("each condition needs an owner and a due date (condition_owner "
                                   "and condition_due_date, or per condition)")
    if role == "approver" and decision != "reject":
        if not d["approved_uses"]:
            raise SignoffError("an approval needs the approved uses (E-23 Appendix 1)")
        if d["next_review_date"] is None:
            raise SignoffError("an approval needs a next review date")
        if d["residual_risk"] is None:
            raise SignoffError("an approval affirms the residual risk assessment: set "
                               "residual_risk (E-23 3.4)")
    return d


def record(reader, writer, caller: Caller, body: dict, today: dt.date | None = None) -> dict:
    """Validate, check separation of duties against the registry as the caller (*reader*), then
    insert one decision with the app's credentials (*writer*), attributed to *caller*."""
    d = validate(body, today)
    inv = reader.run(queries.MODEL_INVENTORY, model_key=d["model_key"])
    if not inv:
        raise SignoffError("Model not found in the registry", 404)
    inv = inv[0]
    if (inv.get("model_version") or None) != d["model_version"]:
        raise SignoffError(
            "The model's harvested version has changed. Reload the page and decide on the "
            "current version.", 409)
    me = caller.name
    details = details_of(inv)
    if _same(me, inv.get("owner")):
        raise SignoffError("Separation of duties: the model owner cannot review or approve "
                           "their own model.", 403)
    if _same(me, details.get("developer")):
        raise SignoffError("Independence: the model developer cannot review or approve the "
                           "model (E-23 3.4).", 403)
    # Process step 1 (Submit): a decision answers a recorded review request for this exact
    # version, and its submitted_by is that request's verified requester.
    submission = _latest_submission(reader, d["model_key"], d["model_version"])
    d["submitted_by"] = submission.get("submitted_by")
    if _same(me, d["submitted_by"]):
        raise SignoffError("Separation of duties: the person who submitted the version for "
                           "review cannot decide on it.", 403)
    if details.get("status") == "decommissioned" and d["decision"] != "reject":
        raise SignoffError("The model is decommissioned (mrm_status). Reactivate it before "
                           "approving it again.", 409)
    _check_tier_policy(reader, d, inv, today)
    if d["role"] == "approver" and d["decision"] in ("approve", "condition"):
        blocks, _ = reader.optional(queries.APPETITE_BLOCKS, model_key=d["model_key"])
        if blocks:
            b = blocks[0]
            raise SignoffError(
                f"Out of risk appetite: limit {b['statement_ref']} '{b['title']}' is exceeded and "
                "set to block approvals in its scope. Record a remediation plan on the Risk "
                "appetite page first (E-23 1.2, 2.2).", 409)
    history, available = reader.optional(queries.MODEL_SIGNOFFS, model_key=d["model_key"])
    if not available:
        raise SignoffError("The sign-off table is not set up yet. Run the setup job.", 404)
    reviews = [h for h in history
               if h.get("role") == "reviewer"
               and (h.get("model_version") or None) == d["model_version"]]
    if d["role"] == "approver":
        if any(_same(me, h.get("decided_by")) for h in reviews):
            raise SignoffError("Separation of duties: the reviewer of this version cannot also "
                               "approve it.", 403)
        latest = reviews[0] if reviews else None  # history is newest first
        if d["decision"] != "reject" and (
            latest is None or latest.get("decision") not in ("approve", "condition")
        ):
            raise SignoffError("An approval needs a reviewer recommendation of approve or "
                               "condition for this version first.", 409)
        if d["decision"] != "reject" and inv.get("endpoint_name"):
            _check_security(reader, d, details, history)
    if d["role"] == "approver" and not d["risk_rating"]:
        d["risk_rating"] = details.get("risk_tier")
    # Bound to evidence (contract rule 4): the current pack hash, read now, not cached.
    pack_rows, _ = reader.optional(queries.EVIDENCE_PACK, model_key=d["model_key"],
                                   model_version=d["model_version"])
    pack = pack_rows[0] if pack_rows else {}
    if d["evidence_hash"] and d["evidence_hash"] != (pack.get("evidence_hash") or "").lower():
        raise SignoffError("The evidence pack for this version has changed since you opened it. "
                           "Reload the page and decide on the current evidence.", 409)
    findings = reader.run(queries.MODEL_FINDINGS, model_key=d["model_key"])
    packs, _ = reader.optional(queries.RULE_PACK_VERSIONS)
    decision_id = str(uuid.uuid4())
    # Write order (contract rule 3, no multi-statement transaction needed): the condition rows
    # first, the decision row last. A condition row whose decision_id has no decision is inert
    # (every reader joins conditions to their decision), so a failure at any point leaves either
    # nothing visible or the complete decision; never a 'condition' approval without its rows.
    conditions = []
    if d["role"] == "approver" and d["decision"] == "condition" and d["condition_rows"]:
        conditions = [{"condition_id": str(uuid.uuid4()), "decision_id": decision_id,
                       "description": c["description"], "owner": c["owner"],
                       "due_date": c["due_date"].isoformat(), "met_at": None, "met_by": None,
                       "met_note": None} for c in d["condition_rows"]]
        writer.run(queries.INSERT_CONDITIONS, rows=json.dumps(conditions))
    writer.run(
        queries.INSERT_SIGNOFF,
        decision_id=decision_id,
        decided_by=me,
        identity_source=caller.source,
        model_key=d["model_key"],
        model_version=d["model_version"],
        role=d["role"],
        decision=d["decision"],
        rationale=d["rationale"],
        conditions=json.dumps(d["conditions"]),
        approved_uses=json.dumps(d["approved_uses"]),
        limitations=json.dumps(d["limitations"]),
        risk_rating=d["risk_rating"],
        evidence_pack_uri=d["evidence_pack_uri"] or pack.get("evidence_pack_uri"),
        findings_snapshot=json.dumps(findings, default=str),
        rule_pack_version=",".join(
            f"{p['pack']}@{p['pack_version']}" for p in packs if p.get("pack")) or None,
        next_review_date=d["next_review_date"].isoformat() if d["next_review_date"] else None,
        residual_risk=d["residual_risk"],
        justification=d["justification"],
        # The data the approval was made on (E-23 3.4): a later schema change is a review trigger.
        data_fingerprint=details.get("data_fingerprint"),
        evidence_hash=pack.get("evidence_hash"),
        evidence_format=pack.get("evidence_format"),
        submitted_by=d["submitted_by"],
    )
    return {"decision_id": decision_id, "decided_by": me, "role": d["role"],
            "submitted_by": d["submitted_by"], "submission_id": submission.get("submission_id"),
            "decision": d["decision"], "model_version": d["model_version"],
            "evidence_hash": pack.get("evidence_hash"),
            "condition_ids": [c["condition_id"] for c in conditions]}


def _latest_submission(reader, model_key: str, model_version: str | None) -> dict:
    """The latest review request for this exact version, or a 409 if there is none."""
    rows, available = reader.optional(queries.LATEST_SUBMISSION, model_key=model_key,
                                      model_version=model_version)
    if not available:
        raise SignoffError("The review-request table is not set up yet. Run the setup job.", 404)
    if not rows or not rows[0].get("submitted_by"):
        raise SignoffError("No review request for this version. The model owner or developer "
                           "records one first (Request review on the Model page).", 409)
    return rows[0]


def record_submission(reader, writer, caller: Caller, body: dict) -> dict:
    """Process step 1 (Submit): the model owner or developer requests review of the harvested
    version. Checked as the caller, written by the app; append only. A later request for the
    same version supersedes the earlier one for new decisions."""
    if not isinstance(body, dict):
        raise SignoffError("the request body must be a JSON object")
    model_key = _text(body, "model_key", required=True, limit=512)
    model_version = _text(body, "model_version", limit=64)
    note = _text(body, "note")
    inv = reader.run(queries.MODEL_INVENTORY, model_key=model_key)
    if not inv:
        raise SignoffError("Model not found in the registry", 404)
    inv = inv[0]
    if (inv.get("model_version") or None) != model_version:
        raise SignoffError("The model's harvested version has changed. Reload the page and "
                           "request review of the current version.", 409)
    details = details_of(inv)
    if details.get("status") == "decommissioned":
        raise SignoffError("The model is decommissioned (mrm_status). Reactivate it before "
                           "requesting review.", 409)
    me = caller.name
    if not (_same(me, inv.get("owner")) or _same(me, details.get("developer"))):
        raise SignoffError("Only the model owner or developer can request review of this "
                           "version.", 403)
    submission_id = str(uuid.uuid4())
    writer.run(queries.INSERT_SUBMISSION, submission_id=submission_id, model_key=model_key,
               model_version=model_version, submitted_by=me, note=note,
               identity_source=caller.source)
    return {"submission_id": submission_id, "model_key": model_key,
            "model_version": model_version, "submitted_by": me}


def mark_condition_met(reader, writer, caller: Caller, body: dict) -> dict:
    """Mark one condition met, once, with a note (contract section 5 "Track"): checked as the
    caller, written by the app with ``met_by`` = the caller.

    Independent verification: the condition's owner, the model owner and the model developer
    cannot mark it met."""
    if not isinstance(body, dict):
        raise SignoffError("the request body must be a JSON object")
    condition_id = _text(body, "condition_id", required=True, limit=64)
    note = _text(body, "met_note", required=True)
    rows, available = reader.optional(queries.CONDITION_ITEM, condition_id=condition_id)
    if not available:
        raise SignoffError("The conditions table is not set up yet. Run the setup job.", 404)
    if not rows:
        raise SignoffError("Unknown condition", 404)
    c = rows[0]
    if c.get("met_at"):
        raise SignoffError("This condition is already marked met.", 409)
    me = caller.name
    for who, label in ((c.get("owner"), "condition owner"), (c.get("model_owner"), "model owner"),
                       (c.get("developer"), "model developer")):
        if _same(me, who):
            raise SignoffError(f"Independence: the {label} cannot mark the condition met; "
                               "another person verifies it.", 403)
    op_id = str(uuid.uuid4())
    result = writer.run(queries.MARK_CONDITION_MET, condition_id=condition_id, met_note=note,
                        met_by=me, met_op_id=op_id)
    if not _recorded_first(result, reader, condition_id, op_id):
        # Another request marked it met between the check above and this insert.
        raise SignoffError("This condition is already marked met.", 409)
    return {"condition_id": condition_id, "met_by": me, "model_key": c.get("model_key")}


def _recorded_first(result: list[dict], reader, condition_id: str, op_id: str) -> bool:
    """Whether this request's mark-met row is the one that counts (the first per condition).

    A count of 0 means the guard skipped it. Two overlapping appends can both land on the
    warehouse, so re-read: if the caller sees a mark-met row, it must carry this request's
    ``met_op_id``. On Lakebase the caller's snapshot predates the write (no row visible); the
    workflow lock and the unique condition_id make the count decisive there."""
    count = (result[0] if result else {}).get("num_affected_rows")
    if count is not None and int(count) == 0:
        return False
    rows, _ = reader.optional(queries.CONDITION_ITEM, condition_id=condition_id)
    winner = (rows[0] if rows else {}).get("met_op_id")
    if winner is None:
        return count is not None and int(count) > 0
    return winner == op_id

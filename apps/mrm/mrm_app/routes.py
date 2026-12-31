"""REST resources. Reads run as the signed-in user. Every write is append-only and goes through
``_signoff_write``: sign-off writes (``mrm_app.signoff``: decisions, conditions met, exemptions,
remediation plans, board-pack approvals) and control attestations (``POST
/api/frameworks/attestations``, ``mrm_app.frameworks``) are checked as the signed-in user, then
written with the app's service principal and attributed to the verified proxy identity (sign-off
data contract 0.3, rule 6: one point of modification).

The app never writes to source assets."""

from __future__ import annotations

from flask import Response, abort, current_app, request, stream_with_context
from flask_restx import Namespace, Resource, fields

from mrm_app import (
    citations,
    current_client,
    current_executor,
    current_settings,
    current_writer_executor,
    frameworks,
    prevalidate,
    signoff,
    signoff_workflow,
)
from mrm_app.auth import ambient_local_dev, auth_mode, caller
from mrm_app.genie import ask
from mrm_app.services import SIGNOFF_STATES, RegistryReader

health_ns = Namespace("health", description="Who am I, and how is the app authenticated")
registry_ns = Namespace("registry", description="Model inventory, evidence and findings")
rules_ns = Namespace("rules", description="Rule packs and agent-proposed rule candidates")
signoff_ns = Namespace("signoff", description="Sign-off status, and recording a decision")
ask_ns = Namespace("ask", description="Ask MRM: Genie over the registry, as the signed-in user")
guidelines_ns = Namespace("guidelines", description="Guideline catalog and citation highlighting")
prevalidate_ns = Namespace("prevalidate", description="On-demand agentic pre-validation (SSE)")
frameworks_ns = Namespace("frameworks", description="Framework readiness from universal controls, "
                          "and control attestations")

MAX_QUESTION = 2000


def _reader() -> RegistryReader:
    s = current_settings()
    return RegistryReader(current_executor(), s.catalog, s.schema, s.evidence_packs)


class _LazyWriter:
    """The app's service-principal writer, built on its first statement, so it exists only once
    every check that runs before the write has passed."""

    def run(self, statement: str, **params) -> list[dict]:
        s = current_settings()
        return RegistryReader(current_writer_executor(), s.catalog, s.schema,
                              s.evidence_packs).run(statement, **params)


_WRITER_NAMES = {"team9": "the FINS review app (fins-ai-risk-signoff)",
                 "import": "the institution's system of record (imported by a job)"}


def _model_signoff_write(fn):
    """A model sign-off write (review request, decision, condition met). Refused with 403 when
    another system records sign-off in this deployment (``MRM_DECISION_WRITER``), so the contract
    tables have one writer. Exemptions, appetite remediation, board packs and control attestations
    are the accelerator's own records and are not affected."""
    s = current_settings()
    if not s.records_decisions:
        abort(403, "Model sign-off in this deployment is recorded in "
                   f"{_WRITER_NAMES[s.decision_writer]}, not in this app.")
    return _signoff_write(fn)


def _signoff_write(fn):
    """Run a sign-off write: verify the caller (proxy header vs the token's current_user()), run
    *fn*'s checks as the caller, and write with the app's service principal. The body's own
    attribution fields, if any, are never read."""
    try:
        with signoff_workflow() as executors:
            if executors is None:
                reader, writer = _reader(), _LazyWriter()
            else:
                settings = current_settings()
                reader, writer = (
                    RegistryReader(x, settings.catalog, settings.schema, settings.evidence_packs)
                    for x in executors
                )
            who = signoff.verify_caller(
                reader, caller(), ambient_local_dev(current_settings().local_dev)
            )
            result = fn(reader, writer, who, request.get_json(silent=True))
        return result, 201
    except signoff.SignoffError as e:
        abort(e.status, str(e))


@health_ns.route("/whoami")
class WhoAmI(Resource):
    def get(self):
        s = current_settings()
        return {
            "caller": caller(),
            "auth_mode": auth_mode(s.local_dev),
            "backend": s.backend,
            "catalog": s.catalog,
            "schema": s.schema,
            "decision_writer": s.decision_writer,
        }


@registry_ns.route("/overview")
class Overview(Resource):
    def get(self):
        return _reader().overview()


@registry_ns.route("/models/<path:model_key>")
class Model(Resource):
    def get(self, model_key):
        if len(model_key) > 512:
            abort(400, "model_key is too long")
        doc = _reader().model(model_key)
        if doc is None:
            abort(404, "Model not found in the registry")
        doc["decision_writer"] = current_settings().decision_writer
        return doc


@rules_ns.route("/catalog")
class RuleCatalog(Resource):
    def get(self):
        return _reader().rule_catalog()


@rules_ns.route("/candidates")
class RuleCandidates(Resource):
    def get(self):
        return _reader().rule_candidates()


@signoff_ns.route("/queue")
class SignoffQueue(Resource):
    @signoff_ns.param("state", "Filter: " + ", ".join(SIGNOFF_STATES))
    def get(self):
        state = request.args.get("state") or None
        if state and state not in SIGNOFF_STATES:
            abort(400, f"state must be one of {', '.join(SIGNOFF_STATES)}")
        return _reader().signoff_queue(state)


decision_model = signoff_ns.model("SignoffDecision", {
    "model_key": fields.String(required=True),
    "model_version": fields.String(required=True, description="The harvested version decided on"),
    "role": fields.String(required=True, enum=list(signoff.ROLES)),
    "decision": fields.String(required=True, enum=list(signoff.DECISIONS)),
    "rationale": fields.String(required=True),
    "conditions": fields.List(fields.Raw, description=(
        "Strings, or {description, owner, due_date}. For an approver 'condition', each needs an "
        "owner and a due date (or condition_owner / condition_due_date); or give a justification")),
    "condition_owner": fields.String(description="Default owner for each condition"),
    "condition_due_date": fields.String(description="Default due date (YYYY-MM-DD)"),
    "approved_uses": fields.List(fields.String, description="Required for an approval"),
    "limitations": fields.List(fields.String),
    "risk_rating": fields.String(description="Affirmed rating; defaults to the risk tier"),
    "evidence_pack_uri": fields.String(description="/Volumes/ path or https:// URL"),
    "next_review_date": fields.String(description="YYYY-MM-DD; required for an approval"),
    "residual_risk": fields.String(enum=list(signoff.RESIDUAL), description="Required for an approval"),
    "justification": fields.String(),
    "evidence_hash": fields.String(description="The pack hash you were shown; refused if changed"),
})


@signoff_ns.route("/decisions")
class SignoffDecisions(Resource):
    @signoff_ns.expect(decision_model)
    def post(self):
        """Append one decision: checked as the signed-in user (separation of duties enforced),
        written by the app's service principal with decided_by from the proxy identity."""
        return _model_signoff_write(signoff.record)


submission_model = signoff_ns.model("Submission", {
    "model_key": fields.String(required=True),
    "model_version": fields.String(description="The harvested version to review"),
    "note": fields.String(description="What changed, or what the reviewer should look at"),
})


@signoff_ns.route("/submissions")
class Submissions(Resource):
    @signoff_ns.expect(submission_model)
    def post(self):
        """Request review of the harvested version (model owner or developer); submitted_by is
        the signed-in user, and decisions on the version take it from here."""
        return _model_signoff_write(signoff.record_submission)


condition_met_model = signoff_ns.model("ConditionMet", {
    "condition_id": fields.String(required=True),
    "met_note": fields.String(required=True, description="Evidence or explanation"),
})


@signoff_ns.route("/conditions/met")
class ConditionMet(Resource):
    @signoff_ns.expect(condition_met_model)
    def post(self):
        """Mark a condition met, once (not by its owner, the model owner or developer); met_by is
        the signed-in user."""
        return _model_signoff_write(signoff.mark_condition_met)


exemption_model = signoff_ns.model("Exemption", {
    "model_name": fields.String(required=True, description="A model in coverage_gaps"),
    "rationale": fields.String(required=True, description="Why its inherent risk is negligible"),
})


@signoff_ns.route("/exemptions")
class Exemptions(Resource):
    @signoff_ns.expect(exemption_model)
    def post(self):
        """Approve a negligible-risk exemption (E-23 2.2), attributed to the signed-in user."""
        return _signoff_write(signoff.record_exemption)


appetite_ns = Namespace("appetite", description="Risk appetite limits vs the inventory (E-23 1.2)")
remediation_model = appetite_ns.model("Remediation", {
    "limit_id": fields.String(required=True),
    "plan": fields.String(required=True, description="Remediation plan and owner"),
    "due_date": fields.String(required=True, description="YYYY-MM-DD"),
})


@appetite_ns.route("")
class Appetite(Resource):
    def get(self):
        return _reader().appetite()


@appetite_ns.route("/remediations")
class Remediations(Resource):
    @appetite_ns.expect(remediation_model)
    def post(self):
        """Record a remediation plan for an exceeded limit, attributed to the signed-in user."""
        return _signoff_write(signoff.record_remediation)


board_model = appetite_ns.model("BoardReport", {
    "period": fields.String(required=True, description="e.g. 2026-Q4"),
    "uri": fields.String(required=True, description="https:// or /Volumes/ link to the approved pack"),
    "summary": fields.String(required=True, description="The pack's headline summary"),
})


@appetite_ns.route("/board-reports")
class BoardReports(Resource):
    @appetite_ns.expect(board_model)
    def post(self):
        """Record the committee's approval of a board pack, attributed to the signed-in user."""
        return _signoff_write(signoff.record_board_report)


ask_model = ask_ns.model("AskRequest", {
    "question": fields.String(required=True, description="A question about the registry"),
    "conversation_id": fields.String(required=False, description="Continue a conversation"),
})


@ask_ns.route("")
class Ask(Resource):
    @ask_ns.expect(ask_model)
    def post(self):
        body = request.get_json(silent=True) or {}
        question = (body.get("question") or "").strip()
        if not question:
            abort(400, "question is required")
        if len(question) > MAX_QUESTION:
            abort(400, f"question is longer than {MAX_QUESTION} characters")
        conversation_id = body.get("conversation_id") or None
        if conversation_id is not None and (
            not isinstance(conversation_id, str) or len(conversation_id) > 128
        ):
            abort(400, "invalid conversation_id")
        s = current_settings()
        client = current_client()
        space_id = current_app.config["MRM_SPACE_RESOLVER"].resolve(
            client, current_executor(), s.catalog, s.schema
        )
        if not space_id:
            return {
                "available": False,
                "message": "The Genie space is not set up yet. Run the setup job, then retry.",
            }, 200
        return {"available": True, **ask(client, space_id, question, conversation_id)}



def _guideline_arg(name: str = "guideline") -> str:
    value = request.args.get(name) or ""
    if not citations.GUIDELINE_KEY.fullmatch(value):
        abort(400, "guideline must be a guideline key from the catalog")
    return value


@guidelines_ns.route("")
class Guidelines(Resource):
    def get(self):
        return _reader().guidelines()


@guidelines_ns.route("/locate")
class GuidelineLocate(Resource):
    @guidelines_ns.param("guideline", "Guideline key")
    @guidelines_ns.param("q", "A short phrase from the guideline (4-200 characters)")
    def get(self):
        guideline = _guideline_arg()
        phrase = " ".join((request.args.get("q") or "").split())
        if not 4 <= len(phrase) <= 200:
            abort(400, "q must be a phrase of 4 to 200 characters")
        phrase = phrase.replace("%", "").replace("_", " ")
        row = _reader().locate(guideline, phrase)
        if not row:
            abort(404, "Phrase not found in the loaded guideline")
        return {"guideline": guideline, "element_id": row.get("element_id"),
                "page_id": row.get("page_id")}


@guidelines_ns.route("/element")
class GuidelineElement(Resource):
    @guidelines_ns.param("guideline", "Guideline key")
    @guidelines_ns.param("element_id", "Parsed element id")
    def get(self):
        try:
            guideline, eid = citations.parse_args(request.args.get("guideline"),
                                                  request.args.get("element_id"))
        except citations.CitationError as e:
            abort(e.status, str(e))
        row = _reader().guideline_element(guideline, eid)
        if not row:
            abort(404, "No such element in the guideline corpus")
        keep = ("guideline", "element_id", "element_type", "content", "page_id")
        provenance = {k: row[k] for k in ("source_sha256", "source_locator") if row.get(k)}
        return {k: row.get(k) for k in keep} | provenance | {"has_image": bool(row.get("image_uri"))}


@guidelines_ns.route("/citation")
class Citation(Resource):
    @guidelines_ns.param("guideline", "Guideline key")
    @guidelines_ns.param("element_id", "Parsed element id")
    @guidelines_ns.produces(["image/png"])
    def get(self):
        try:
            guideline, eid = citations.parse_args(request.args.get("guideline"),
                                                  request.args.get("element_id"))
            png = citations.render(_reader().guideline_element(guideline, eid), current_client())
        except citations.CitationError as e:
            abort(e.status, str(e))
        return Response(png, mimetype="image/png",
                        headers={"Cache-Control": "private, max-age=3600"})


@prevalidate_ns.route("/stream")
class PrevalidateStream(Resource):
    @prevalidate_ns.param("model_key", "Registry model key")
    @prevalidate_ns.param("guideline", "Guideline key")
    @prevalidate_ns.produces(["text/event-stream"])
    def get(self):
        model_key = request.args.get("model_key") or ""
        if not model_key or len(model_key) > 512:
            abort(400, "model_key is required")
        guideline = _guideline_arg()
        client = current_client()
        try:
            inputs = prevalidate.load_inputs(_reader(), model_key, guideline)
        except prevalidate.PrevalidateError as e:
            abort(e.status, str(e))
        complete = current_app.config["MRM_COMPLETE_FACTORY"](
            client, current_settings().llm_endpoint)
        return Response(
            stream_with_context(prevalidate.stream(inputs, complete, guideline)),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _model_arg() -> str:
    value = (request.args.get("model") or "").strip()
    if len(value) > 512:
        abort(400, "model is too long")
    return value


@frameworks_ns.route("")
class Frameworks(Resource):
    def get(self):
        """Every loaded framework with status counts (one model with ?model=, else all)."""
        return frameworks.summary(_reader(), _model_arg())


@frameworks_ns.route("/<string:framework_id>")
class Framework(Resource):
    def get(self, framework_id):
        """A framework's requirements, with one model's status per requirement (?model=)."""
        out = frameworks.framework(_reader(), framework_id, _model_arg())
        if out is None:
            abort(404, "Unknown framework")
        return out


@frameworks_ns.route("/controls/<path:model_key>")
class ModelControls(Resource):
    def get(self, model_key):
        """A model's state per universal control: rules, failures and attestations."""
        return frameworks.model_controls(_reader(), model_key)


attestation_model = frameworks_ns.model("Attestation", {
    "model_key": fields.String(required=True),
    "control_id": fields.String(required=True),
    "status": fields.String(required=True, enum=list(frameworks.STATUSES)),
    "note": fields.String(required=True, description="What was reviewed, and the conclusion"),
    "evidence_uri": fields.String(description="/Volumes/ path or https:// URL (required for met)"),
    "valid_until": fields.String(description="YYYY-MM-DD; blank = no expiry"),
    "this_version_only": fields.Boolean(description="Attest the current version only"),
})


@frameworks_ns.route("/attestations")
class Attestations(Resource):
    @frameworks_ns.expect(attestation_model)
    def post(self):
        """Append one control attestation for a model: checked as the signed-in user, written by
        the app's service principal with attested_by from the proxy identity."""
        return _signoff_write(frameworks.record_attestation)

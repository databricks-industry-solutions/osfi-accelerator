"""REST resources. Read-only: the app never writes to the registry."""

from __future__ import annotations

from flask import abort, current_app, request
from flask_restx import Namespace, Resource, fields

from mrm_app import current_client, current_executor, current_settings
from mrm_app.auth import auth_mode, caller
from mrm_app.genie import ask
from mrm_app.services import SIGNOFF_STATES, RegistryReader

health_ns = Namespace("health", description="Who am I, and how is the app authenticated")
registry_ns = Namespace("registry", description="Model inventory, evidence and findings")
rules_ns = Namespace("rules", description="Rule packs and agent-proposed rule candidates")
signoff_ns = Namespace("signoff", description="Sign-off status (read-only)")
ask_ns = Namespace("ask", description="Ask MRM: Genie over the registry, as the signed-in user")

MAX_QUESTION = 2000


def _reader() -> RegistryReader:
    s = current_settings()
    return RegistryReader(current_executor(), s.catalog, s.schema)


@health_ns.route("/whoami")
class WhoAmI(Resource):
    def get(self):
        s = current_settings()
        return {
            "caller": caller(),
            "auth_mode": auth_mode(s.local_dev),
            "catalog": s.catalog,
            "schema": s.schema,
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

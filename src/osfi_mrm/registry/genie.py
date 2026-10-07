"""Pure helpers for building a Genie space configuration payload."""

from __future__ import annotations

import hashlib
import json

from databricks.sdk.errors import NotFound

SPACE_TITLE = "MRM Registry"
SPACE_DESCRIPTION = "Ask questions about the OSFI E-23 model inventory, evidence and gaps."
TABLES = ("mrm_scorecard", "model_inventory", "gap_findings", "harvest_scopes")
SAMPLE_QUESTIONS = (
    "Which models have high severity gaps?",
    "How many models are unregistered?",
    "List models missing monitoring.",
    "Show the MRM scorecard by use case.",
)


def _question_id(question: str) -> str:
    """Deterministic 32-char lowercase hex id for a sample question.

    The Genie API requires each sample question to carry a lowercase 32-hex
    `id`. Deriving it from the question text (md5, non-crypto) keeps it stable
    across create/update calls so re-running the space upsert does not churn ids.
    """
    return hashlib.md5(question.encode("utf-8"), usedforsecurity=False).hexdigest()


def build_serialized_space(
    catalog: str,
    registry_schema: str,
    table_names: list[str],
    sample_questions: list[str],
) -> dict:
    """Return a Genie space configuration object (version 2).

    Returned as a ``dict`` (a JSON *object*). The caller ``json.dumps`` this and
    sends it as the ``serialized_space`` string field of
    ``POST/PATCH /api/2.0/genie/spaces`` (verified: the field is a JSON string
    whose content is this object).

    Shape (verified live against the Genie API):
    - ``data_sources.tables`` — the UC tables/views the space queries.
    - ``config.sample_questions`` — each ``{"id": <32-hex>, "question": [text]}``
      (``question`` must be an array; ``id`` a lowercase 32-hex string).

    Freeform ``instructions`` are intentionally omitted: that sub-structure is
    meant to be round-tripped from an exported space, not hand-authored. Genie's
    semantic grounding here comes from the UC table/column COMMENTs set by the
    genie-readiness notebook.

    Parameters
    ----------
    catalog:
        Unity Catalog catalog name.
    registry_schema:
        Schema (database) name inside the catalog.
    table_names:
        Table/view names (within *catalog*.*registry_schema*) to expose.
    sample_questions:
        Suggested question strings shown to Genie space users.

    Returns
    -------
    dict
        The version-2 space configuration object.
    """
    # The Genie API requires data_sources.tables to be sorted by identifier.
    identifiers = sorted(f"{catalog}.{registry_schema}.{t}" for t in table_names)
    space: dict = {
        "version": 2,
        "data_sources": {"tables": [{"identifier": i} for i in identifiers]},
    }
    if sample_questions:
        space["config"] = {
            "sample_questions": [
                {"id": _question_id(q), "question": [q]} for q in sample_questions
            ]
        }
    return space


def upsert_space(
    w,
    settings,
    warehouse_id: str,
    app_principal: str | None = None,
    recorded_id: str | None = None,
) -> str:
    """Create the "MRM Registry" Genie space, or update the one setup recorded; return its id.

    Ownership is by id only: *recorded_id* is the id setup stored on the registry schema. Spaces
    are never searched or adopted by title, so a user's own space is never modified. If the
    recorded space no longer exists (404) a new one is created; the caller re-records the id.

    The space is created at setup time (not declared as a bundle resource) because the Genie
    API rejects a space whose tables do not exist yet, and the registry tables are created by
    the setup job, after ``bundle deploy``. The raw REST endpoint is used because the typed SDK
    methods send ``serialized_space`` in a form the server rejects; a ``json.dumps`` string is
    accepted. When *app_principal* is given it is granted ``CAN_RUN`` on the space.
    """
    serialized = json.dumps(
        build_serialized_space(
            settings.catalog, settings.registry_schema, list(TABLES), list(SAMPLE_QUESTIONS)
        )
    )
    space_id = None
    if recorded_id:
        try:
            w.api_client.do("GET", f"/api/2.0/genie/spaces/{recorded_id}")
            space_id = recorded_id
        except NotFound:
            space_id = None
    if space_id:
        # Re-send warehouse_id so a space pinned to another warehouse is corrected on re-run.
        w.api_client.do(
            "PATCH",
            f"/api/2.0/genie/spaces/{space_id}",
            body={"serialized_space": serialized, "warehouse_id": warehouse_id},
        )
    else:
        res = w.api_client.do(
            "POST",
            "/api/2.0/genie/spaces",
            body={
                "warehouse_id": warehouse_id,
                "serialized_space": serialized,
                "title": SPACE_TITLE,
                "description": SPACE_DESCRIPTION,
            },
        )
        space_id = res["space_id"]
    if app_principal:
        w.api_client.do(
            "PATCH",  # PATCH adds/updates this principal; PUT would replace the whole ACL
            f"/api/2.0/permissions/genie/{space_id}",
            body={
                "access_control_list": [
                    {"service_principal_name": app_principal, "permission_level": "CAN_RUN"}
                ]
            },
        )
    return space_id

"""Test doubles for the Flask app: a recording SQL executor and a fake workspace client."""

from __future__ import annotations

from types import SimpleNamespace as NS

from mrm_app import queries
from mrm_app.settings import Settings
from mrm_app.sql import StatementError

SETTINGS = Settings(catalog="cat", schema="reg", warehouse_id="wh", local_dev=False)
TOKEN = "dapi-secret-token-value"
OBO = {"X-Forwarded-Access-Token": TOKEN, "X-Forwarded-Email": "viewer-one"}

NAME_OF = {v: k for k, v in queries.ALL.items()}


class FakeExecutor:
    def __init__(self, responses: dict | None = None):
        self.responses = responses or {}
        self.calls: list[tuple[str, dict]] = []

    def run(self, statement, params):
        name = NAME_OF[statement]
        self.calls.append((name, dict(params)))
        r = self.responses.get(name, [])
        if isinstance(r, Exception):
            raise r
        return r(params) if callable(r) else r


def missing(table="x"):
    return StatementError(f"[TABLE_OR_VIEW_NOT_FOUND] The table {table} cannot be found",
                          "TABLE_OR_VIEW_NOT_FOUND")


class FakeGenie:
    def __init__(self, message=None, result=None):
        self.message = message
        self.result = result
        self.calls = []

    def start_conversation_and_wait(self, space_id, content, timeout=None):
        self.calls.append(("start", space_id, content))
        return self.message

    def create_message_and_wait(self, space_id, conversation_id, content, timeout=None):
        self.calls.append(("continue", space_id, conversation_id, content))
        return self.message

    def get_message_attachment_query_result(self, space_id, conv, msg, att):
        return self.result


class FakeSchemas:
    def __init__(self, props=None, error=None):
        self.props, self.error = props, error

    def get(self, full_name):
        if self.error:
            raise self.error
        return NS(properties=self.props)


class FakeFiles:
    def __init__(self, blobs=None):
        self.blobs, self.calls = blobs or {}, []

    def download(self, path):
        import io

        self.calls.append(path)
        if path not in self.blobs:
            from databricks.sdk.errors import NotFound
            raise NotFound("missing")
        return NS(contents=io.BytesIO(self.blobs[path]))


class FakeClient:
    def __init__(self, genie=None, schemas=None, files=None):
        self.genie = genie or FakeGenie()
        self.schemas = schemas or FakeSchemas({})
        self.files = files or FakeFiles()


def make_app(executor, client=None, settings=SETTINGS, complete=None):
    from mrm_app import create_app

    seen = []

    def client_factory(token):
        seen.append(token)
        return client or FakeClient()

    def complete_factory(c, endpoint):
        seen.append(("endpoint", endpoint))
        return complete or (lambda messages: "{}")

    app = create_app(settings=settings, client_factory=client_factory,
                     executor_factory=lambda c, s: executor, complete_factory=complete_factory)
    app.testing = True
    app.config["SEEN_TOKENS"] = seen
    return app

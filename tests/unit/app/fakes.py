"""Test doubles for the Flask app: a recording SQL executor and a fake workspace client.

The app has two SQL identities: the caller's (reads and checks) and the app's service principal
(sign-off writes). ``make_app`` gives each its own executor; by default the writer shares the
reader's responses and ``calls`` list (so a test can follow the whole request in order) and also
records its own statements in ``writes``, while ``reads`` holds the caller's.
"""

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
        self.reads: list[tuple[str, dict]] = []
        self.writes: list[tuple[str, dict]] = []

    def _answer(self, statement, params, log):
        name = NAME_OF[statement]
        self.calls.append((name, dict(params)))
        log.append((name, dict(params)))
        r = self.responses.get(name, [])
        if isinstance(r, Exception):
            raise r
        return r(params) if callable(r) else r

    def run(self, statement, params):
        return self._answer(statement, params, self.reads)

    def as_writer(self):
        """An executor for the app's service principal that answers from the same responses."""
        parent = self

        class _Writer:
            def run(self, statement, params):
                return parent._answer(statement, params, parent.writes)

        return _Writer()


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


APP_SP = "app-service-principal"


def make_app(executor, client=None, settings=SETTINGS, complete=None, writer=None):
    """*writer* is the executor of the app's service principal (default: ``executor.as_writer()``).
    ``SEEN_TOKENS`` records each client built: the caller's token, or ``APP_SP`` for the app's."""
    from mrm_app import create_app

    seen = []
    app_client = FakeClient()
    writer = writer or executor.as_writer()

    def client_factory(token):
        seen.append(token)
        return client or FakeClient()

    def app_client_factory():
        seen.append(APP_SP)
        return app_client

    def complete_factory(c, endpoint):
        seen.append(("endpoint", endpoint))
        return complete or (lambda messages: "{}")

    def executor_factory(c, s):
        return writer if c is app_client else executor

    app = create_app(settings=settings, client_factory=client_factory,
                     executor_factory=executor_factory, complete_factory=complete_factory,
                     app_client_factory=app_client_factory)
    app.testing = True
    app.config["SEEN_TOKENS"] = seen
    return app


def as_user(user: str) -> dict:
    """Request headers for *user*: their forwarded token and the proxy's identity header."""
    return {**OBO, "X-Forwarded-Email": user}

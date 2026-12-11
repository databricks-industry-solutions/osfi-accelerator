"""Authentication: the caller's token for reads and checks, the app's own identity for writes.

Databricks Apps forwards the signed-in user's token in ``X-Forwarded-Access-Token`` (scoped by the
app's ``user_api_scopes``). Every request builds a ``WorkspaceClient`` from that token, so the
registry reads, the warehouse queries, Genie and every authorization and independence check run
with the user's own Unity Catalog grants.

Sign-off writes are the exception (sign-off data contract 0.3, rule 6: one point of
modification). After the checks pass, the insert runs with :func:`app_client`: the SDK's default
credentials, which inside Databricks Apps are the app's service principal. The person is named
from the proxy's ``X-Forwarded-Email`` header (:func:`caller`), which ``signoff.verify_caller``
compares with ``current_user()`` on the user's token before any write.

Off-platform there is no forwarded token. Set ``MRM_LOCAL_DEV=1`` to fall back to the ambient SDK
auth (a CLI profile or environment variables) for both reads and writes. Without it, a request
with no token is rejected. Local-dev mode is refused whenever a Databricks Apps runtime marker is
set (``settings.APPS_RUNTIME_MARKERS``): ``create_app()`` and ``Settings.from_env`` raise
``SettingsError`` at startup, and every request ignores the flag.

Tokens are never logged or returned.
"""

from __future__ import annotations

import os

from flask import request

from mrm_app.settings import in_databricks_apps

TOKEN_HEADER = "X-Forwarded-Access-Token"


class AuthError(Exception):
    """The request cannot be authenticated."""

    def __init__(self, message: str, status: int = 401):
        super().__init__(message)
        self.status = status


def caller() -> str | None:
    """The signed-in user as forwarded by the Databricks Apps proxy: ``X-Forwarded-Email``, else
    ``X-Forwarded-User``. Writes record it as ``decided_by`` only after it matches the token."""
    value = request.headers.get("X-Forwarded-Email") or request.headers.get("X-Forwarded-User")
    return value.strip() if value and value.strip() else None


def local_dev_allowed(local_dev: bool) -> bool:
    """Local-dev mode, only off-platform: never when a Databricks Apps runtime marker is set,
    whatever ``MRM_LOCAL_DEV`` says (checked per request, as well as at startup)."""
    return local_dev and not in_databricks_apps()


def auth_mode(local_dev: bool) -> str:
    if request.headers.get(TOKEN_HEADER):
        return "obo"
    return "local-dev" if local_dev_allowed(local_dev) else "none"


def default_client_factory(token: str | None):
    """Build a WorkspaceClient for the user's token, or the ambient client when *token* is None."""
    from databricks.sdk import WorkspaceClient

    if token is None:
        return WorkspaceClient()
    return WorkspaceClient(host=os.environ.get("DATABRICKS_HOST"), token=token, auth_type="pat")


def ambient_local_dev(local_dev: bool) -> bool:
    """True when this request runs on the ambient local-dev credentials (no forwarded token)."""
    return local_dev_allowed(local_dev) and not request.headers.get(TOKEN_HEADER)


def app_client(app_client_factory):
    """The app's own client (its service principal in Databricks Apps), used only for writes."""
    try:
        return app_client_factory()
    except ValueError as e:  # SDK config error
        raise AuthError("Could not build the app's service principal client", 500) from e


def user_client(client_factory, local_dev: bool):
    """Return the per-request client, or raise :class:`AuthError`."""
    token = request.headers.get(TOKEN_HEADER)
    if token:
        try:
            return client_factory(token)
        except ValueError as e:  # SDK config error; the message never contains the token
            raise AuthError("Could not build a client for the forwarded user token", 500) from e
    if local_dev_allowed(local_dev):
        return client_factory(None)
    raise AuthError("No forwarded user token. Open the app through Databricks Apps.", 401)

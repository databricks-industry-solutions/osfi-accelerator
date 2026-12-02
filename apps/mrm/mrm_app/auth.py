"""On-behalf-of-user authentication.

Databricks Apps forwards the signed-in user's token in ``X-Forwarded-Access-Token`` (scoped by the
app's ``user_api_scopes``). Every request builds a ``WorkspaceClient`` from that token, so the
registry reads, the warehouse queries and Genie all run with the user's own Unity Catalog grants.

Off-platform there is no forwarded token. Set ``MRM_LOCAL_DEV=1`` to fall back to the ambient SDK
auth (a CLI profile or environment variables). Without it, a request with no token is rejected.

Tokens are never logged or returned.
"""

from __future__ import annotations

import os

from flask import request

TOKEN_HEADER = "X-Forwarded-Access-Token"


class AuthError(Exception):
    """The request cannot be authenticated."""

    def __init__(self, message: str, status: int = 401):
        super().__init__(message)
        self.status = status


def caller() -> str | None:
    """The signed-in user as forwarded by Databricks Apps (for display and audit only)."""
    return request.headers.get("X-Forwarded-Email") or request.headers.get("X-Forwarded-User")


def auth_mode(local_dev: bool) -> str:
    if request.headers.get(TOKEN_HEADER):
        return "obo"
    return "local-dev" if local_dev else "none"


def default_client_factory(token: str | None):
    """Build a WorkspaceClient for the user's token, or the ambient client when *token* is None."""
    from databricks.sdk import WorkspaceClient

    if token is None:
        return WorkspaceClient()
    return WorkspaceClient(host=os.environ.get("DATABRICKS_HOST"), token=token, auth_type="pat")


def user_client(client_factory, local_dev: bool):
    """Return the per-request client, or raise :class:`AuthError`."""
    token = request.headers.get(TOKEN_HEADER)
    if token:
        try:
            return client_factory(token)
        except ValueError as e:  # SDK config error; the message never contains the token
            raise AuthError("Could not build a client for the forwarded user token", 500) from e
    if local_dev:
        return client_factory(None)
    raise AuthError("No forwarded user token. Open the app through Databricks Apps.", 401)

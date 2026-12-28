"""MRM Registry: a Flask app over the accelerator's registry tables.

``/`` serves the single-page UI, ``/api`` the REST API. ``/swagger.json`` and the ``/swagger``
UI are off unless ``MRM_API_DOCS=1``. Every read and
check runs on behalf of the signed-in user; sign-off writes run with the app's service principal
after the checks pass (see ``mrm_app.auth``).
"""

from __future__ import annotations

import logging
import os
import threading
from contextlib import contextmanager

_lakebase_lock = threading.Lock()

from flask import Flask, g, send_from_directory
from flask_restx import Api

from mrm_app.auth import AuthError, app_client, default_client_factory, user_client
from mrm_app.genie import SpaceResolver
from mrm_app.settings import Settings, SettingsError
from mrm_app.sql import SqlExecutor, StatementError

logger = logging.getLogger("mrm_app")


def _configure_logging() -> None:
    level = getattr(logging, (os.environ.get("MRM_LOG_LEVEL") or "INFO").upper(), logging.INFO)
    logger.setLevel(level)
    if not logger.handlers:
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
        logger.addHandler(h)
    logger.propagate = False


def create_app(settings: Settings | None = None, client_factory=None, executor_factory=None,
               complete_factory=None, app_client_factory=None):
    """Application factory. The factories are injectable so tests run without a workspace.

    *client_factory(token)* builds the caller's client; *app_client_factory()* builds the app's
    own client (default: the SDK's default credentials, the app's service principal); and
    *executor_factory(client, settings)* runs SQL for either on the configured warehouse.
    """
    _configure_logging()
    from mrm_app.settings import api_docs_flag, check_local_dev, local_dev_flag

    # Refuse to start with local-dev mode in the Databricks Apps runtime, for both paths: explicit
    # settings, or settings read lazily from the environment (gunicorn's mrm_app.wsgi). The
    # per-request guard in mrm_app.auth stays as a second line.
    check_local_dev(settings.local_dev if settings is not None else local_dev_flag())
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.config["MRM_SETTINGS"] = settings
    app.config["MRM_CLIENT_FACTORY"] = client_factory or default_client_factory
    app.config["MRM_APP_CLIENT_FACTORY"] = app_client_factory or (
        lambda: default_client_factory(None))
    app.config["MRM_EXECUTOR_FACTORY"] = executor_factory or (
        lambda client, s: SqlExecutor(client, s.warehouse_id)
    )
    app.config["MRM_LAKEBASE_POOLS"] = None
    app.config["MRM_SPACE_RESOLVER"] = SpaceResolver()
    if complete_factory is None:
        from mrm_app.prevalidate import serving_complete as complete_factory
    app.config["MRM_COMPLETE_FACTORY"] = complete_factory

    @app.route("/")
    def _index():
        return send_from_directory(app.static_folder, "index.html")

    # The API description is off by default: served only with an explicit MRM_API_DOCS=1.
    # (Api(app, add_specs=...) ignores the flag in flask-restx 1.3: pass it to init_app.)
    docs = api_docs_flag()
    api = Api(
        version="1.0",
        title="MRM Registry API",
        description="Model inventory, evidence, rule-pack findings and sign-off status",
        doc="/swagger" if docs else False,
    )
    api.init_app(app, add_specs=docs)
    from mrm_app.routes import (
        appetite_ns,
        ask_ns,
        frameworks_ns,
        guidelines_ns,
        health_ns,
        prevalidate_ns,
        registry_ns,
        rules_ns,
        signoff_ns,
    )

    api.add_namespace(health_ns, path="/api/health")
    api.add_namespace(registry_ns, path="/api/registry")
    api.add_namespace(rules_ns, path="/api/rules")
    api.add_namespace(signoff_ns, path="/api/signoff")
    api.add_namespace(appetite_ns, path="/api/appetite")
    api.add_namespace(ask_ns, path="/api/ask")
    api.add_namespace(guidelines_ns, path="/api/guidelines")
    api.add_namespace(prevalidate_ns, path="/api/prevalidate")
    api.add_namespace(frameworks_ns, path="/api/frameworks")

    # Error bodies are generic on purpose: SDK and warehouse messages can carry hosts, ids or
    # object names, so the detail is logged server side only.
    @api.errorhandler(AuthError)
    def _auth(e):
        return {"message": str(e)}, e.status

    @api.errorhandler(SettingsError)
    def _settings(e):
        logger.error("Configuration error: %s", e)
        return {"message": "The app is not configured (catalog, schema or warehouse)."}, 500

    @api.errorhandler(StatementError)
    def _statement(e):
        logger.warning("Statement failed [%s]: %s", e.code, e)
        if e.code in ("40001", "40P01"):
            return {"message": "Registry changed during this workflow. Reload and retry."}, 409
        if e.missing_object:
            return {"message": "Registry table not found. Run the setup and refresh jobs."}, 404
        if "PERMISSION" in f"{e.code} {e}".upper() or "INSUFFICIENT" in f"{e.code} {e}".upper():
            return {"message": "You do not have access to the MRM registry."}, 403
        return {"message": "The registry query failed."}, 502

    @api.errorhandler(Exception)
    def _any(e):
        from databricks.sdk.errors import DatabricksError, NotFound, PermissionDenied

        if isinstance(e, PermissionDenied):
            logger.warning("Permission denied: %s", e)
            return {"message": "You do not have access to this resource."}, 403
        if isinstance(e, NotFound):
            logger.warning("Not found: %s", e)
            return {"message": "Not found."}, 404
        if isinstance(e, DatabricksError):
            logger.warning("Databricks API error: %s", e)
            return {"message": "A Databricks API call failed."}, 502
        code = getattr(e, "code", None)
        # werkzeug HTTPException (abort); 503 is a feature that is switched off.
        if isinstance(code, int) and (400 <= code < 500 or code == 503):
            return {"message": getattr(e, "description", "Bad request")}, code
        logger.exception("Unhandled error")
        return {"message": "Internal error."}, 500

    return app


def current_settings() -> Settings:
    from flask import current_app

    s = current_app.config.get("MRM_SETTINGS")
    if s is None:
        s = Settings.from_env()
        current_app.config["MRM_SETTINGS"] = s
    return s


def current_client():
    from flask import current_app

    if "mrm_client" not in g:
        g.mrm_client = user_client(
            current_app.config["MRM_CLIENT_FACTORY"], current_settings().local_dev
        )
    return g.mrm_client


def current_executor():
    from flask import current_app

    if "mrm_executor" not in g:
        s = current_settings()
        client = current_client()
        if s.backend == "lakebase":
            from flask import request

            from mrm_app.auth import TOKEN_HEADER
            from mrm_app.lakebase import executor

            token = request.headers.get(TOKEN_HEADER)
            if not token:
                raise AuthError("Lakebase requires a forwarded user credential", 401)
            g.mrm_executor = executor(client, s, current_lakebase_pools(), token)
        else:
            g.mrm_executor = current_app.config["MRM_EXECUTOR_FACTORY"](client, s)
    return g.mrm_executor


def current_writer_executor():
    """The executor for sign-off writes: the app's service principal on the same warehouse.

    Call it only after the caller's checks pass. It never carries the caller's token.
    """
    from flask import current_app

    if "mrm_writer" not in g:
        g.mrm_writer = current_app.config["MRM_EXECUTOR_FACTORY"](
            app_client(current_app.config["MRM_APP_CLIENT_FACTORY"]), current_settings()
        )
    return g.mrm_writer


def current_lakebase_pools():
    """Lazily create process-local connection pools after loading validated settings."""
    from flask import current_app

    from mrm_app.lakebase import LakebasePools

    with _lakebase_lock:
        if current_app.config["MRM_LAKEBASE_POOLS"] is None:
            current_app.config["MRM_LAKEBASE_POOLS"] = LakebasePools(current_settings())
    return current_app.config["MRM_LAKEBASE_POOLS"]


@contextmanager
def signoff_workflow():
    """Keep caller checks and app writes inside one synchronized Lakebase workflow."""
    from flask import current_app, request

    from mrm_app.auth import TOKEN_HEADER

    settings = current_settings()
    if settings.backend != "lakebase":
        yield None
        return
    from mrm_app.lakebase import workflow

    token = request.headers.get(TOKEN_HEADER)
    client = current_client()
    if not token:
        raise AuthError("Lakebase requires a forwarded user credential", 401)
    # Reuse the SDK client so its OAuth auth provider and writer pool survive requests.
    with _lakebase_lock:
        if "MRM_LAKEBASE_APP_CLIENT" not in current_app.config:
            current_app.config["MRM_LAKEBASE_APP_CLIENT"] = app_client(
                current_app.config["MRM_APP_CLIENT_FACTORY"]
            )
        writer_client = current_app.config["MRM_LAKEBASE_APP_CLIENT"]
    with workflow(client, writer_client, settings, current_lakebase_pools(), token) as executors:
        yield executors

"""App settings, read from the environment the bundle wires (see resources/app.yml).

Only plain identifiers are accepted for the catalog and schema, so a bad value fails at startup
instead of reaching SQL.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ENDPOINT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,120}$")
DEFAULT_LLM_ENDPOINT = "databricks-claude-sonnet-4-6"
# Which system records model sign-off (review requests, reviewer/approver/security decisions and
# conditions met) in this deployment. ``accelerator``: this app. ``team9``: the FINS review app
# (fins-ai-risk-signoff) publishes to the same contract tables. ``import``: a GRC system of
# record (for example SAS MRM or ServiceNow) is imported by a job. Only one writer per install.
DECISION_WRITERS = ("accelerator", "team9", "import")


class SettingsError(RuntimeError):
    """A required setting is missing or malformed."""


# Set by the Databricks Apps runtime for every deployed app (the bundle's gunicorn command binds
# to DATABRICKS_APP_PORT). Their presence means the app is deployed, where local-dev mode (ambient
# credentials, no proxy identity check) must never apply.
APPS_RUNTIME_MARKERS = ("DATABRICKS_APP_NAME", "DATABRICKS_APP_PORT")


def in_databricks_apps(env=None) -> bool:
    """True when a Databricks Apps runtime marker is set in *env* (default: the process env)."""
    env = os.environ if env is None else env
    return any((env.get(m) or "").strip() for m in APPS_RUNTIME_MARKERS)


def check_local_dev(local_dev: bool, env=None) -> None:
    """Raise :class:`SettingsError` if local-dev mode is on in the Databricks Apps runtime."""
    if local_dev and in_databricks_apps(env):
        raise SettingsError(
            "MRM_LOCAL_DEV=1 is set on a deployed Databricks App "
            f"({' / '.join(APPS_RUNTIME_MARKERS)} present). Local-dev mode uses ambient "
            "credentials and skips the proxy identity check; remove MRM_LOCAL_DEV.")


def local_dev_flag(env=None) -> bool:
    """``MRM_LOCAL_DEV`` from *env* (default: the process env)."""
    env = os.environ if env is None else env
    return (env.get("MRM_LOCAL_DEV") or "").strip() == "1"


def identifier(value: str | None, what: str) -> str:
    """Return *value* if it is a plain SQL identifier, else raise :class:`SettingsError`."""
    if not isinstance(value, str) or not _IDENT.fullmatch(value):
        raise SettingsError(f"{what} must be a plain identifier, got {value!r}")
    return value


@dataclass(frozen=True)
class Settings:
    catalog: str
    schema: str
    warehouse_id: str
    local_dev: bool = False
    llm_endpoint: str = DEFAULT_LLM_ENDPOINT
    # The evidence_packs source (sign-off data contract 0.3, 3.3): catalog.schema.name, read
    # only. None means <catalog>.<schema>.evidence_packs.
    evidence_packs_source: str | None = None
    decision_writer: str = "accelerator"

    backend: str = "warehouse"
    lakebase_schema: str = "mrm_registry"
    lakebase_endpoint: str = ""
    pghost: str = ""
    pgdatabase: str = ""
    pgport: int = 5432

    @property
    def registry(self) -> str:
        return f"{self.catalog}.{self.schema}"

    @property
    def evidence_packs(self) -> str:
        return self.evidence_packs_source or f"{self.registry}.evidence_packs"

    @classmethod
    def from_env(cls, env: dict | None = None) -> Settings:
        env = os.environ if env is None else env
        warehouse = (env.get("DATABRICKS_WAREHOUSE_ID") or "").strip()
        if not warehouse:
            raise SettingsError("DATABRICKS_WAREHOUSE_ID is not set")
        backend = env.get("MRM_BACKEND", "warehouse").strip()
        if backend not in ("warehouse", "lakebase"):
            raise SettingsError("MRM_BACKEND must be warehouse or lakebase")
        if backend == "lakebase":
            for key in ("LAKEBASE_ENDPOINT", "PGHOST", "PGDATABASE"):
                if not env.get(key):
                    raise SettingsError(f"{key} is required for Lakebase")
            if not re.fullmatch(
                r"projects/[^/]+/branches/[^/]+/endpoints/[^/]+", env["LAKEBASE_ENDPOINT"]
            ):
                raise SettingsError("LAKEBASE_ENDPOINT must name an Autoscaling endpoint")
        try:
            port = int(env.get("PGPORT", "5432"))
        except ValueError as e:
            raise SettingsError("PGPORT must be an integer") from e
        if not 1 <= port <= 65535:
            raise SettingsError("PGPORT must be between 1 and 65535")
        local_dev = local_dev_flag(env)
        check_local_dev(local_dev, env)
        return cls(
            backend=backend,
            lakebase_schema=identifier(
                env.get("MRM_LAKEBASE_SCHEMA", "mrm_registry"), "MRM_LAKEBASE_SCHEMA"
            ),
            lakebase_endpoint=env.get("LAKEBASE_ENDPOINT", ""),
            pghost=env.get("PGHOST", ""),
            pgdatabase=env.get("PGDATABASE", ""),
            pgport=port,
            catalog=identifier((env.get("MRM_CATALOG") or "").strip(), "MRM_CATALOG"),
            schema=identifier(
                (env.get("MRM_REGISTRY_SCHEMA") or "mrm_registry").strip(), "MRM_REGISTRY_SCHEMA"
            ),
            warehouse_id=warehouse,
            local_dev=local_dev,
            llm_endpoint=_endpoint((env.get("MRM_LLM_ENDPOINT") or DEFAULT_LLM_ENDPOINT).strip()),
            evidence_packs_source=_qualified((env.get("MRM_EVIDENCE_PACKS") or "").strip()),
            decision_writer=_decision_writer((env.get("MRM_DECISION_WRITER") or "").strip()),
        )

    @property
    def records_decisions(self) -> bool:
        """True when this app is the system that records model sign-off."""
        return self.decision_writer == "accelerator"


def _decision_writer(value: str) -> str:
    """``MRM_DECISION_WRITER``: blank means ``accelerator``."""
    value = value or "accelerator"
    if value not in DECISION_WRITERS:
        raise SettingsError(
            f"MRM_DECISION_WRITER must be one of {', '.join(DECISION_WRITERS)}, got {value!r}")
    return value


def _qualified(value: str) -> str | None:
    """A ``catalog.schema.name`` of plain identifiers, or None when blank."""
    if not value:
        return None
    parts = value.split(".")
    if len(parts) != 3:
        raise SettingsError(f"MRM_EVIDENCE_PACKS must be catalog.schema.name, got {value!r}")
    return ".".join(identifier(p, "MRM_EVIDENCE_PACKS") for p in parts)


def _endpoint(value: str) -> str:
    if not _ENDPOINT.fullmatch(value):
        raise SettingsError(f"MRM_LLM_ENDPOINT is not a serving endpoint name: {value!r}")
    return value

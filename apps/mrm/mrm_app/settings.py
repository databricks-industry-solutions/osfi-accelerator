"""App settings, read from the environment the bundle wires (see resources/app.yml).

Only plain identifiers are accepted for the catalog and schema, so a bad value fails at startup
instead of reaching SQL.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class SettingsError(RuntimeError):
    """A required setting is missing or malformed."""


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

    @property
    def registry(self) -> str:
        return f"{self.catalog}.{self.schema}"

    @classmethod
    def from_env(cls, env: dict | None = None) -> Settings:
        env = os.environ if env is None else env
        warehouse = (env.get("DATABRICKS_WAREHOUSE_ID") or "").strip()
        if not warehouse:
            raise SettingsError("DATABRICKS_WAREHOUSE_ID is not set")
        return cls(
            catalog=identifier((env.get("MRM_CATALOG") or "").strip(), "MRM_CATALOG"),
            schema=identifier(
                (env.get("MRM_REGISTRY_SCHEMA") or "mrm_registry").strip(), "MRM_REGISTRY_SCHEMA"
            ),
            warehouse_id=warehouse,
            local_dev=(env.get("MRM_LOCAL_DEV") or "").strip() == "1",
        )

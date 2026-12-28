"""Typed settings shared by every notebook and job.

All catalog/schema names flow through ``identifier`` before they are used to
build SQL, so an unsafe widget value fails fast instead of reaching Spark.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

DEFAULT_REGISTRY_SCHEMA = "mrm_registry"
DEFAULT_SAMPLES_SCHEMA = "mrm_samples"
EVIDENCE_PACKS_TABLE = "evidence_packs"
WIDGETS = ("catalog", "registry_schema", "samples_schema", "discovery_scopes", "llm_endpoint",
           "evidence_packs")


def require_llm_endpoint(endpoint: str | None) -> str:
    """Return the model serving endpoint, or raise: AI features are off until one is set."""
    value = (endpoint or "").strip()
    if not value:
        raise ValueError("llm_endpoint is not set: AI features are off by default. Pass "
                         "--var llm_endpoint=<serving endpoint> to the bundle to turn them on.")
    return value


def identifier(value: str, what: str) -> str:
    """Return *value* if it is a plain SQL identifier, else raise ``ValueError``."""
    if not isinstance(value, str) or not _IDENT.fullmatch(value):
        raise ValueError(f"invalid {what}: {value!r}")
    return value


@dataclass(frozen=True)
class Scope:
    """A discovery scope: a whole catalog (``schema is None``) or one schema."""

    catalog: str
    schema: str | None = None

    def contains(self, catalog: str, schema: str) -> bool:
        return catalog == self.catalog and (self.schema is None or schema == self.schema)

    def __str__(self) -> str:
        return self.catalog if self.schema is None else f"{self.catalog}.{self.schema}"


def qualified_name(value: str, what: str) -> str:
    """Return *value* if it is ``catalog.schema.object`` of plain identifiers, else raise."""
    parts = (value or "").split(".")
    if len(parts) != 3:
        raise ValueError(f"invalid {what} (expected catalog.schema.name): {value!r}")
    return ".".join(identifier(p, what) for p in parts)


def parse_scopes(raw: str) -> list[Scope]:
    """Parse ``"cat, cat.schema, ..."`` into validated, de-duplicated scopes."""
    scopes: list[Scope] = []
    for part in (p.strip() for p in (raw or "").split(",")):
        if not part:
            continue
        pieces = part.split(".")
        if len(pieces) > 2:
            raise ValueError(f"invalid scope (expected catalog or catalog.schema): {part!r}")
        catalog = identifier(pieces[0], "scope catalog")
        schema = identifier(pieces[1], "scope schema") if len(pieces) == 2 else None
        scope = Scope(catalog, schema)
        if scope not in scopes:
            scopes.append(scope)
    return scopes


def _widget(dbutils, name: str) -> str:
    try:
        return (dbutils.widgets.get(name) or "").strip()
    except Exception:  # noqa: BLE001 # widget not declared in this notebook
        return ""


def declare_widgets(dbutils) -> None:
    """Declare the standard settings widgets (values come from job parameters)."""
    for name in WIDGETS:
        dbutils.widgets.text(name, "")


@dataclass(frozen=True)
class Settings:
    catalog: str
    registry_schema: str
    samples_schema: str
    discovery_scopes: tuple[Scope, ...]
    llm_endpoint: str
    # The evidence_packs source (sign-off data contract 0.3, section 3.3): a full three-part name
    # published by the system that builds packs. None means <registry>.evidence_packs.
    evidence_packs_source: str | None = None

    @property
    def registry(self) -> str:
        return f"{self.catalog}.{self.registry_schema}"

    @property
    def evidence_packs(self) -> str:
        """The evidence_packs object every reader uses (read only to the accelerator)."""
        return self.evidence_packs_source or f"{self.registry}.{EVIDENCE_PACKS_TABLE}"

    @property
    def evidence_packs_in_registry(self) -> bool:
        """True when the source is ``<registry>.evidence_packs``, where setup may create a
        placeholder; any other name is external and never created, altered or dropped."""
        return self.evidence_packs == f"{self.registry}.{EVIDENCE_PACKS_TABLE}"

    @property
    def samples(self) -> str:
        return f"{self.catalog}.{self.samples_schema}"

    def table(self, name: str) -> str:
        return f"{self.registry}.{identifier(name, 'table')}"

    @classmethod
    def from_widgets(cls, dbutils) -> Settings:
        catalog = _widget(dbutils, "catalog")
        if not catalog:
            raise ValueError("catalog is required (pass --var catalog=<name> to the bundle)")
        catalog = identifier(catalog, "catalog")
        registry_schema = identifier(
            _widget(dbutils, "registry_schema") or DEFAULT_REGISTRY_SCHEMA, "registry_schema"
        )
        samples_schema = identifier(
            _widget(dbutils, "samples_schema") or DEFAULT_SAMPLES_SCHEMA, "samples_schema"
        )
        scopes = parse_scopes(
            _widget(dbutils, "discovery_scopes") or f"{catalog}.{samples_schema}"
        )
        evidence_packs = _widget(dbutils, "evidence_packs")
        return cls(
            catalog=catalog,
            registry_schema=registry_schema,
            samples_schema=samples_schema,
            discovery_scopes=tuple(scopes),
            llm_endpoint=_widget(dbutils, "llm_endpoint"),  # blank: AI features are off
            evidence_packs_source=(qualified_name(evidence_packs, "evidence_packs")
                                   if evidence_packs else None),
        )

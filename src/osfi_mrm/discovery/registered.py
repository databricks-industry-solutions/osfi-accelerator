"""Discover UC-registered models inside a scope (server-side listing per schema)."""

from __future__ import annotations

from osfi_mrm import tags
from osfi_mrm.config import Scope


def warn_skipped(what: str, error: Exception) -> None:
    print(f"WARNING: discovery skipped {what}: {type(error).__name__}: {error}")


def schemas_in_scope(w, scope: Scope) -> list[str]:
    if scope.schema is not None:
        return [scope.schema]
    return sorted(
        s.name for s in w.schemas.list(catalog_name=scope.catalog)
        if s.name != "information_schema"
    )


def _filter_name(name: str) -> str:
    """Return *name* for an MLflow ``name='...'`` filter; reject characters that could
    break out of the quoted literal."""
    if "'" in name or "\\" in name:
        raise ValueError(f"unsupported character in model name: {name!r}")
    return name


def selected_version(client, name: str, aliases: dict) -> tuple[str | None, str | None]:
    """Review @candidate when present, otherwise @champion, otherwise the latest version.

    Candidate selection does not promote or serve a model. Keep champion_version separate
    in the inventory so a new candidate can enter review while an older version serves.
    """
    selected = aliases.get("candidate") or aliases.get("champion")
    if selected is not None:
        mv = client.get_model_version(name, selected)
        return mv.version, mv.run_id
    versions = list(client.search_model_versions(f"name='{_filter_name(name)}'"))
    if not versions:
        return None, None
    latest = max(versions, key=lambda v: int(v.version))
    return latest.version, latest.run_id


def _target(client, scope: Scope, schema: str, name: str) -> dict | None:
    _filter_name(name)
    rm = client.get_registered_model(name)
    rm_tags = dict(rm.tags or {})
    if tags.is_excluded(rm_tags):
        return None
    _, run_id = selected_version(client, name, dict(rm.aliases or {}))
    experiment_id = client.get_run(run_id).info.experiment_id if run_id else None
    return {
        "kind": "registered",
        "catalog": scope.catalog,
        "schema": schema,
        "registered_model_name": name,
        "experiment_name": None,
        "experiment_id": experiment_id,
        "run_id": run_id,
        "use_case": tags.get(rm_tags, "use_case") or name.rsplit(".", 1)[-1],
    }


def discover_registered(client, w, scope: Scope, failures: list | None = None) -> list[dict]:
    """Registered models in *scope*. A model (or schema) that cannot be read is skipped with
    a warning and recorded in *failures* as ``(key, error)``: the model name, or
    ``schema:<catalog>.<schema>`` when the schema itself cannot be listed."""
    failures = failures if failures is not None else []
    targets: list[dict] = []
    for schema in schemas_in_scope(w, scope):
        try:
            infos = list(w.registered_models.list(catalog_name=scope.catalog, schema_name=schema))
        except Exception as e:  # noqa: BLE001 # one unreadable schema must not abort refresh
            key = f"schema:{scope.catalog}.{schema}"
            warn_skipped(key, e)
            failures.append((key, e))
            continue
        for info in infos:
            name = info.full_name
            try:
                target = _target(client, scope, schema, name)
            except Exception as e:  # noqa: BLE001 # one bad model must not abort refresh
                warn_skipped(name, e)
                failures.append((name, e))
                continue
            if target is not None:
                targets.append(target)
    return targets

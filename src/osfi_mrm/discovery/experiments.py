"""Discover experiment-only (unregistered) models opted in with ``mrm_in_scope=true``."""

from __future__ import annotations

import json

from osfi_mrm import tags
from osfi_mrm.config import Scope, identifier
from osfi_mrm.discovery.registered import warn_skipped


def _location(parts: list[str], what: str) -> tuple[str, str]:
    return identifier(parts[0], f"{what} catalog"), identifier(parts[1], f"{what} schema")


def experiment_location(
    exp_tags: dict, run_tags: dict, dataset_tables: list[str]
) -> tuple[str, str] | None:
    """Resolve (catalog, schema): explicit ``mrm_schema`` tag, else the first logged input table.

    The resolved parts must be plain identifiers (``ValueError`` otherwise): they end up in
    the registry and in SQL.
    """
    explicit = tags.first("schema", run_tags, exp_tags)
    if explicit is not None:
        parts = explicit.split(".")
        return _location(parts, "mrm_schema") if len(parts) == 2 else None
    for table in dataset_tables:
        parts = table.split(".")
        if len(parts) == 3:
            return _location(parts, "input table")
    return None


def dataset_source(source: str | None) -> dict | None:
    """Decode a dataset ``source`` JSON string; ``None`` when it is not a JSON object."""
    try:
        decoded = json.loads(source or "{}")
    except ValueError:
        return None
    return decoded if isinstance(decoded, dict) else None


def _input_tables(run) -> list[str]:
    tables = []
    for di in run.inputs.dataset_inputs or []:
        name = (dataset_source(di.dataset.source) or {}).get("delta_table_name")
        if name:
            tables.append(name)
    return tables


def _target(client, exp, scopes: list[Scope]) -> dict | None:
    exp_tags = dict(exp.tags or {})
    if tags.is_excluded(exp_tags):
        return None
    latest = client.search_runs(
        [exp.experiment_id],
        filter_string="attributes.status = 'FINISHED'",
        order_by=["attributes.start_time DESC"],
        max_results=1,
    )
    if not latest:
        return None
    run = client.get_run(latest[0].info.run_id)
    run_tags = dict(run.data.tags or {})
    if tags.is_excluded(run_tags):
        return None
    location = experiment_location(exp_tags, run_tags, _input_tables(run))
    if location is None or not any(s.contains(*location) for s in scopes):
        return None
    return {
        "kind": "unregistered",
        "catalog": location[0],
        "schema": location[1],
        "registered_model_name": None,
        "experiment_name": exp.name,
        "experiment_id": exp.experiment_id,
        "run_id": run.info.run_id,
        "use_case": tags.first("use_case", run_tags, exp_tags)
        or exp.name.rstrip("/").rsplit("/", 1)[-1],
    }


def _opted_in_experiments(client, failures: list) -> list:
    """Every experiment tagged ``mrm_in_scope=true``, following ``page_token`` to the end."""
    found, token = [], None
    while True:
        try:
            page = client.search_experiments(
                filter_string=f"tags.`{tags.IN_SCOPE}` = 'true'", page_token=token)
        except Exception as e:  # noqa: BLE001 # recorded; protects experiment-only rows
            warn_skipped("experiments:*", e)
            failures.append(("experiments:*", e))
            return found
        found.extend(page)
        token = getattr(page, "token", None)
        if not token:
            return found


def discover_experiment_models(client, scopes: list[Scope],
                               failures: list | None = None) -> list[dict]:
    """Opted-in experiment-only models. An experiment that cannot be read is skipped with a
    warning and recorded in *failures* as ``("experiment:<id>", error)``. If the experiment
    search itself fails, ``("experiments:*", error)`` is recorded (it protects every
    experiment-only registry row) and the experiments from earlier pages are kept."""
    failures = failures if failures is not None else []
    targets: list[dict] = []
    for exp in _opted_in_experiments(client, failures):
        try:
            target = _target(client, exp, scopes)
        except Exception as e:  # noqa: BLE001 # one bad experiment must not abort refresh
            warn_skipped(f"experiment {exp.experiment_id} ({exp.name})", e)
            failures.append((f"experiment:{exp.experiment_id}", e))
            continue
        if target is not None:
            targets.append(target)
    return targets

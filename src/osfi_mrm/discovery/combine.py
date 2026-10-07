"""Combine registered and experiment-only discovery into one de-duplicated target list."""

from __future__ import annotations

from osfi_mrm.config import Scope
from osfi_mrm.discovery.experiments import discover_experiment_models
from osfi_mrm.discovery.registered import discover_registered, warn_skipped
from osfi_mrm.harvest.assemble import model_key


def union_targets(registered: list[dict], experiment_models: list[dict]) -> list[dict]:
    """Registered wins: drop an experiment-only target whose run or experiment backs a
    registered model, so a model is never counted twice."""
    runs = {t["run_id"] for t in registered if t.get("run_id")}
    experiments = {t["experiment_id"] for t in registered if t.get("experiment_id")}
    out = list(registered)
    for t in experiment_models:
        if t["run_id"] in runs or t["experiment_id"] in experiments:
            continue
        out.append(t)
    return out


def assign_model_keys(targets: list[dict]) -> list[dict]:
    """Set ``model_key`` on every target: the UC full name for registered models,
    ``<cat>.<schema>.exp:<leaf>@<experiment_id>`` for experiment-only models."""
    return [{**t, "model_key": model_key(
        t["catalog"], t["schema"], registered_model_name=t.get("registered_model_name"),
        experiment_name=t.get("experiment_name"), experiment_id=t.get("experiment_id"))}
        for t in targets]


def discover(client, w, scopes: list[Scope], failures: list | None = None) -> list[dict]:
    """All targets in *scopes*, each with its ``model_key``.

    Unreadable models, experiments, schemas or scopes are skipped with a warning and
    appended to *failures* as ``(key, error)`` so the caller can avoid pruning them.
    """
    failures = failures if failures is not None else []
    registered: dict[str, dict] = {}
    for scope in scopes:
        try:
            found = discover_registered(client, w, scope, failures)
        except Exception as e:  # noqa: BLE001 # e.g. the catalog cannot be listed
            warn_skipped(f"scope:{scope}", e)
            failures.append((f"scope:{scope}", e))
            continue
        for t in found:
            registered.setdefault(t["registered_model_name"], t)
    targets = union_targets(list(registered.values()),
                            discover_experiment_models(client, scopes, failures))
    return assign_model_keys(targets)

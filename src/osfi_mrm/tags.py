"""Governance tag contract.

Keys are ``mrm_``-namespaced on UC registered models, model versions, MLflow
experiments and runs. The separator is an underscore because Unity Catalog rejects
``.`` and ``=`` in registered-model and model-version tag keys
(``INVALID_PARAMETER_VALUE: Tag key contains reserved characters``). Readers fall
back to the plain key (``use_case``, ``owner``, ``model_type``) so assets tagged before the
contract still resolve.
"""

from __future__ import annotations

NAMESPACE = "mrm_"
IN_SCOPE = "mrm_in_scope"
EXCLUDE = "mrm_exclude"


def get(tags: dict | None, key: str) -> str | None:
    if not tags:
        return None
    value = tags.get(NAMESPACE + key) or tags.get(key)
    return value or None


def first(key: str, *tag_dicts: dict | None) -> str | None:
    for d in tag_dicts:
        value = get(d, key)
        if value is not None:
            return value
    return None


def is_true(value: str | None) -> bool:
    return value is not None and value.strip().lower() in {"true", "1", "yes"}


def is_excluded(*tag_dicts: dict | None) -> bool:
    return is_true(first("exclude", *tag_dicts))


def split_list(value: str | None) -> list[str]:
    return [p.strip() for p in (value or "").split(",") if p.strip()]

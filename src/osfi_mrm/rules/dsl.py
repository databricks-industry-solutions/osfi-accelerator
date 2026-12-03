"""A small, data-only condition language for evidence rules.

Rules are YAML (or JSON) data, never code, so a rule written by a person and a rule proposed by an
agent go through the same validator and the same evaluator. A condition is one of:

``{"all": [cond, ...]}`` / ``{"any": [cond, ...]}`` / ``{"not": cond}``
    Boolean combinators.
``{"field": path, "op": op, "value": v}``
    A predicate on one field. ``value_field`` (a model field) may replace ``value``.
``{"count": collection, "where": cond, "op": cmp, "value": n}``
    Count the items of ``edges`` / ``snapshots`` / ``signoffs`` that match ``where`` (optional)
    and compare the count. Inside ``where``, ``field`` names an item field and ``value_field``
    names a model field.

Ops: ``is_null``, ``not_null``, ``truthy``, ``falsy``, ``eq``, ``ne``, ``in``, ``not_in``,
``contains``, ``gt``, ``gte``, ``lt``, ``lte``, ``past`` (a date/time before *now*).
"""

from __future__ import annotations

import datetime as _dt
from typing import Any

from osfi_mrm.rules import evidence

UNARY = {"is_null", "not_null", "truthy", "falsy", "past"}
BINARY = {"eq", "ne", "in", "not_in", "contains", "gt", "gte", "lt", "lte"}
COUNT_OPS = {"eq", "ne", "gt", "gte", "lt", "lte"}
MAX_DEPTH = 8


# --------------------------------------------------------------------------- evaluation


def _plain(value: Any) -> Any:
    # Spark VARIANT values (VariantVal) expose toPython(); Row objects expose asDict().
    if hasattr(value, "toPython"):
        return value.toPython()
    if hasattr(value, "asDict"):
        return value.asDict()
    return value


def resolve(obj: dict | None, path: str) -> Any:
    """Return the value at a dotted *path*, or ``None`` when any step is missing."""
    cur: Any = obj
    for part in path.split("."):
        cur = _plain(cur)
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return _plain(cur)


def _as_dt(value: Any) -> _dt.datetime | None:
    if isinstance(value, _dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=_dt.UTC)
    if isinstance(value, _dt.date):
        return _dt.datetime(value.year, value.month, value.day, tzinfo=_dt.UTC)
    if isinstance(value, str):
        try:
            return _as_dt(_dt.datetime.fromisoformat(value))
        except ValueError:
            return None
    return None


def _compare(op: str, left: Any, right: Any, now: _dt.datetime) -> bool:
    if op == "is_null":
        return left is None
    if op == "not_null":
        return left is not None
    if op == "truthy":
        return bool(left)
    if op == "falsy":
        return not left
    if op == "past":
        t = _as_dt(left)
        return t is not None and t < now
    if op == "eq":
        return left == right
    if op == "ne":
        return left != right
    if op == "in":
        return left in (right or [])
    if op == "not_in":
        return left not in (right or [])
    if op == "contains":
        return left is not None and right in left
    if left is None or right is None:
        return False
    try:
        return {"gt": left > right, "gte": left >= right,
                "lt": left < right, "lte": left <= right}[op]
    except TypeError:
        return False


def evaluate(cond: dict, record: dict, now: _dt.datetime, item: dict | None = None) -> bool:
    """Evaluate *cond* against an evidence *record* (and the current collection *item*)."""
    if "all" in cond:
        return all(evaluate(c, record, now, item) for c in cond["all"])
    if "any" in cond:
        return any(evaluate(c, record, now, item) for c in cond["any"])
    if "not" in cond:
        return not evaluate(cond["not"], record, now, item)
    if "count" in cond:
        where = cond.get("where")
        items = record.get(cond["count"]) or []
        n = sum(1 for it in items if where is None or evaluate(where, record, now, _plain(it)))
        return _compare(cond["op"], n, cond["value"], now)
    source = item if item is not None else record
    left = resolve(source, cond["field"])
    right = resolve(record, cond["value_field"]) if "value_field" in cond else cond.get("value")
    return _compare(cond["op"], left, right, now)


# --------------------------------------------------------------------------- validation


def validate(cond: Any, where: str = "when", collection: str | None = None,
             depth: int = 0, field_ok=None) -> list[str]:
    """Return a list of problems with *cond* (empty when it is valid).

    *field_ok* checks top-level field names; the default is the model evidence vocabulary. Other
    callers (risk appetite limits over ``model_facts``) pass their own.
    """
    field_ok = field_ok or evidence.record_field_ok
    if depth > MAX_DEPTH:
        return [f"{where}: nested deeper than {MAX_DEPTH}"]
    if not isinstance(cond, dict) or not cond:
        return [f"{where}: a condition must be a non-empty mapping"]
    errs: list[str] = []
    if "all" in cond or "any" in cond:
        key = "all" if "all" in cond else "any"
        if set(cond) != {key}:
            return [f"{where}: '{key}' takes no sibling keys"]
        if not isinstance(cond[key], list) or not cond[key]:
            return [f"{where}.{key}: must be a non-empty list"]
        for i, c in enumerate(cond[key]):
            errs += validate(c, f"{where}.{key}[{i}]", collection, depth + 1, field_ok)
        return errs
    if "not" in cond:
        if set(cond) != {"not"}:
            return [f"{where}: 'not' takes no sibling keys"]
        return validate(cond["not"], f"{where}.not", collection, depth + 1, field_ok)
    if "count" in cond:
        if collection is not None:
            return [f"{where}: count cannot be nested inside another count"]
        name = cond["count"]
        if name not in evidence.COLLECTIONS:
            return [f"{where}: unknown collection {name!r}"]
        extra = set(cond) - {"count", "where", "op", "value"}
        if extra:
            errs.append(f"{where}: unknown keys {sorted(extra)}")
        if cond.get("op") not in COUNT_OPS:
            errs.append(f"{where}: count op must be one of {sorted(COUNT_OPS)}")
        if not isinstance(cond.get("value"), int) or isinstance(cond.get("value"), bool):
            errs.append(f"{where}: count value must be an integer")
        if "where" in cond:
            errs += validate(cond["where"], f"{where}.where", name, depth + 1, field_ok)
        return errs
    if "field" not in cond:
        return [f"{where}: expected one of all/any/not/count/field"]
    extra = set(cond) - {"field", "op", "value", "value_field"}
    if extra:
        errs.append(f"{where}: unknown keys {sorted(extra)}")
    field, op = cond["field"], cond.get("op")
    ok = (evidence.item_field_ok(collection, field) if collection
          else field_ok(field))
    if not isinstance(field, str) or not ok:
        scope = f"collection {collection!r}" if collection else "the model"
        errs.append(f"{where}: unknown field {field!r} for {scope}")
    if op in UNARY:
        if "value" in cond or "value_field" in cond:
            errs.append(f"{where}: op {op!r} takes no value")
    elif op in BINARY:
        if ("value" in cond) == ("value_field" in cond):
            errs.append(f"{where}: op {op!r} needs exactly one of value / value_field")
        if "value_field" in cond and not field_ok(cond["value_field"]):
            errs.append(f"{where}: unknown value_field {cond['value_field']!r}")
        if op in {"in", "not_in"} and "value" in cond and not isinstance(cond["value"], list):
            errs.append(f"{where}: op {op!r} needs a list value")
    else:
        errs.append(f"{where}: unknown op {op!r}")
    return errs

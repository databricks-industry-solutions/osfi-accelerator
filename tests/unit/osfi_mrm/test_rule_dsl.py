import datetime as dt

import pytest

from osfi_mrm.rules import dsl

NOW = dt.datetime(2027, 6, 1, tzinfo=dt.UTC)
REC = {"model_key": "m", "owner": None, "model_type": "agent", "endpoint_name": "ep",
       "model_version": "3", "details": {"risk_tier": "high"},
       "edges": [{"edge_type": "data"}, {"edge_type": "model"}],
       "snapshots": [], "signoffs": [{"role": "approver", "decision": "approve",
                                      "model_version": "3", "next_review_date": "2027-01-01"}]}


@pytest.mark.parametrize("cond, expected", [
    ({"field": "owner", "op": "is_null"}, True),
    ({"field": "model_type", "op": "in", "value": ["agent", "glm"]}, True),
    ({"field": "details.risk_tier", "op": "eq", "value": "high"}, True),
    ({"not": {"field": "endpoint_name", "op": "truthy"}}, False),
    ({"count": "edges", "where": {"field": "edge_type", "op": "eq", "value": "data"},
      "op": "eq", "value": 1}, True),
    ({"count": "signoffs", "where": {"all": [
        {"field": "model_version", "op": "eq", "value_field": "model_version"},
        {"field": "next_review_date", "op": "past"}]}, "op": "gt", "value": 0}, True),
    ({"any": [{"field": "owner", "op": "not_null"}, {"count": "snapshots", "op": "eq",
                                                      "value": 0}]}, True),
    ({"field": "model_version", "op": "gt", "value": 5}, False),  # str vs int: no crash
])
def test_evaluate(cond, expected):
    assert dsl.validate(cond) == []
    assert dsl.evaluate(cond, REC, NOW) is expected


@pytest.mark.parametrize("cond, fragment", [
    ({"field": "password", "op": "is_null"}, "unknown field"),
    ({"field": "owner", "op": "exec"}, "unknown op"),
    ({"field": "owner", "op": "eq"}, "exactly one of value"),
    ({"field": "owner", "op": "is_null", "value": 1}, "takes no value"),
    ({"count": "secrets", "op": "eq", "value": 0}, "unknown collection"),
    ({"count": "edges", "op": "eq", "value": "0"}, "integer"),
    ({"count": "edges", "where": {"field": "owner", "op": "is_null"}, "op": "eq", "value": 0},
     "unknown field 'owner' for collection"),
    ({"count": "edges", "where": {"count": "snapshots", "op": "eq", "value": 0}, "op": "eq",
      "value": 0}, "nested inside another count"),
    ({"all": []}, "non-empty list"),
    ({"field": "owner", "op": "in", "value": "x"}, "list value"),
    ("owner is null", "non-empty mapping"),
])
def test_validate_rejects(cond, fragment):
    errs = dsl.validate(cond)
    assert errs and any(fragment in e for e in errs), errs


def test_validate_depth_limit():
    cond = {"field": "owner", "op": "is_null"}
    for _ in range(dsl.MAX_DEPTH + 2):
        cond = {"not": cond}
    assert any("deeper" in e for e in dsl.validate(cond))

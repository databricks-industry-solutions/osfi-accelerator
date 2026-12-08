import json

import pytest
from agent.handler import BadRequest, handle, parse_request

from osfi_mrm.frameworks.idempotent import MemoryLedger


def model(system, user):
    return json.dumps({"requirements": [{"id": "1", "title": "Inventory",
                                         "quote": "Keep an inventory of all models.",
                                         "controls": [{"id": "governance.inventory",
                                                       "evidence": "an inventory of all models"}]}]})


def test_handle_is_idempotent_across_calls():
    payload = {"filename": "ZZ_Body_Policy_2026.pdf",
               "pages": [[1, "1. Keep an inventory of all models."]], "headings": {}}
    ledger = MemoryLedger()
    first = handle(payload, call_model=model, model="m", ledger=ledger)
    again = handle(payload, call_model=model, model="m", ledger=ledger)
    assert again["cached"] and again["document"] == first["document"]


@pytest.mark.parametrize("payload", [None, {}, {"filename": "x"}, {"filename": "x", "pages": [1]},
                                     {"filename": "x", "pages": []}])
def test_bad_requests_are_rejected(payload):
    with pytest.raises(BadRequest):
        parse_request(payload)


@pytest.mark.parametrize("automated", ["governance.inventory", ["nope.x"], [1]])
def test_bad_automation_lists_are_rejected(automated):
    with pytest.raises(BadRequest, match="automated"):
        parse_request({"filename": "x.pdf", "pages": [[1, "t"]], "automated": automated})


def test_agent_and_client_compute_the_same_content_key():
    """The client's key (with_automation on its side) is the key the agent stores under."""
    from osfi_mrm.frameworks.contract import load_controls, with_automation
    from osfi_mrm.frameworks.idempotent import content_key

    pages = [(1, "1. Keep an inventory of all models.")]
    client = with_automation(load_controls(), {"governance.inventory"})
    payload = {"filename": "ZZ_Body_Policy_2026.pdf", "pages": [list(p) for p in pages],
               "headings": {}, "automated": ["governance.inventory"]}
    out = handle(payload, call_model=model, model="m", ledger=MemoryLedger())
    assert out["content_key"] == content_key("ZZ_Body_Policy_2026.pdf", pages, {}, client, "m")
    plain = handle({**payload, "automated": []}, call_model=model, model="m",
                   ledger=MemoryLedger())
    assert plain["content_key"] != out["content_key"]

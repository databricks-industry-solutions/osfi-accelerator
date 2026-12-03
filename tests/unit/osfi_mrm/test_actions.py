from __future__ import annotations

import pytest

from osfi_mrm import actions


class _Client:
    def __init__(self):
        self.calls = []

    def create_registered_model(self, name, tags=None, description=None):
        self.calls.append(("create", name, tags, description))

    def set_registered_model_tag(self, name, key, value):
        self.calls.append(("tag", name, key, value))


class _Models:
    def __init__(self):
        self.updates = []

    def update(self, full_name, owner):
        self.updates.append((full_name, owner))


class _W:
    def __init__(self):
        self.registered_models = _Models()


def test_register_external_model_creates_a_metadata_only_uc_model():
    c, w = _Client(), _W()
    actions.register_external_model(
        "cat.mrm_external.vendor_score", "Vendor bureau score used in adjudication.",
        developer="Vendor team", risk_tier="tier_2", owner="credit-risk", deployed_on="2025-04-01",
        client=c, w=w)
    kind, name, tags, desc = c.calls[0]
    assert (kind, name) == ("create", "cat.mrm_external.vendor_score")
    assert tags == {"mrm_model_origin": "vendor", "mrm_developer": "Vendor team",
                    "mrm_risk_tier": "tier_2", "mrm_deployed_on": "2025-04-01"}
    assert desc.startswith("Vendor bureau")
    assert w.registered_models.updates == [("cat.mrm_external.vendor_score", "credit-risk")]


@pytest.mark.parametrize("kwargs,msg", [
    ({"name": "bad name", "description": "d"}, "catalog.schema.model"),
    ({"name": "a.b.c", "description": " "}, "description"),
    ({"name": "a.b.c", "description": "d", "origin": "unknown"}, "origin"),
    ({"name": "a.b.c", "description": "d", "deployed_on": "soon"}, "YYYY-MM-DD"),
])
def test_register_validates(kwargs, msg):
    with pytest.raises(ValueError, match=msg):
        actions.register_external_model(client=_Client(), **kwargs)


def test_decommission_sets_native_tags_and_keeps_the_model():
    c = _Client()
    out = actions.decommission_model("a.b.c", "Replaced by v2", retain_until="2028-12-31",
                                     client=c)
    import datetime as dt

    assert out == {"mrm_status": "decommissioned", "mrm_decommission_reason": "Replaced by v2",
                   "mrm_decommissioned_on": dt.datetime.now(dt.UTC).date().isoformat(),
                   "mrm_retain_until": "2028-12-31"}
    assert [k for _, _, k, _ in c.calls] == list(out)
    assert all(kind == "tag" for kind, *_ in c.calls)  # no delete, no alias removal
    with pytest.raises(ValueError, match="reason"):
        actions.decommission_model("a.b.c", "", client=c)
    actions.reactivate_model("a.b.c", client=c)
    assert c.calls[-1] == ("tag", "a.b.c", "mrm_status", "active")

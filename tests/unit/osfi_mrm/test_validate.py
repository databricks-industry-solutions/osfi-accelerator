from osfi_mrm.validate import check_registry, failures


def _inv(key, schema="smp", **kw):
    row = {"model_key": key, "catalog": "c", "schema": schema, "use_case": "u",
           "harvested_at": "2026-01-01", "registration_status": "registered",
           "endpoint_name": None, "model_type": "classifier"}
    row.update(kw)
    return row


def _names(checks):
    return [c.name for c in failures(checks)]


def test_validate_empty_registry_passes():
    assert failures(check_registry([], [], [], [], 0, ("c", "smp"))) == []


def test_samples_archetypes_all_present_passes():
    inv = [_inv("c.smp.pd", endpoint_name="ep"),
           _inv("c.smp.exp:claims", registration_status="unregistered", model_type="glm"),
           _inv("c.smp.sim", model_type="simulation"),
           _inv("c.smp.agent", model_type="agent")]
    edges = [{"model_key": "c.smp.sim", "edge_type": "model", "provenance": "asserted"}]
    assert failures(check_registry(inv, edges, [], [], 4, ("c", "smp"))) == []


def test_missing_archetype_is_reported():
    inv = [_inv("c.smp.pd", endpoint_name="ep")]
    assert _names(check_registry(inv, [], [], [], 1, ("c", "smp"))) == [
        "samples: experiment-only model", "samples: model-of-models asserted edge",
        "samples: agent model",
    ]


def test_byo_registry_skips_archetypes():
    inv = [_inv("c.other.m", schema="other")]
    assert failures(check_registry(inv, [], [], [], 1, ("c", "smp"))) == []


def test_integrity_violations():
    inv = [_inv("k1"), _inv("k1"), _inv("k2", use_case=None)]
    findings = [{"model_key": "ghost", "dimension": "registration", "severity": "info"},
                {"model_key": "k2", "dimension": "vibes", "severity": "critical"}]
    edges = [{"model_key": "ghost", "edge_type": "data", "provenance": "native"}]
    snaps = [{"model_key": "ghost2"}]
    assert _names(check_registry(inv, edges, snaps, findings, 2, None)) == [
        "inventory: unique model_key", "inventory: required fields",
        "findings: reference inventory", "findings: valid dimension and severity",
        "lineage: reference inventory", "monitoring: reference inventory",
        "scorecard: one row per model",
    ]

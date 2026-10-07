from osfi_mrm.gaps.run import assess


def test_assess_groups_evidence_per_model_and_returns_all_keys():
    inv = [
        {"model_key": "m1", "registered_model_name": None, "registration_status": "unregistered",
         "champion_version": None, "owner": None, "model_type": None, "endpoint_name": None},
        {"model_key": "m2", "registered_model_name": "c.s.m2", "registration_status": "registered",
         "champion_version": "1", "owner": "o", "model_type": "classifier",
         "endpoint_name": None},
    ]
    edges = [{"model_key": "m2", "edge_type": "data", "target": "c.s.t", "provenance": "native"}]
    findings, keys = assess(inv, edges, [])
    assert keys == ["m1", "m2"]
    # m2's data edge closes its data_lineage gap; m1 (experiment-only, no evidence) keeps it.
    assert [(f["model_key"], f["dimension"], f["severity"]) for f in findings] == [
        ("m1", "registration", "info"),
        ("m1", "ownership", "info"),
        ("m1", "model_type", "info"),
        ("m1", "data_lineage", "warn"),
        ("m1", "monitoring", "info"),
        ("m2", "monitoring", "warn"),
    ]


def test_assess_empty_registry():
    assert assess([], [], []) == ([], [])

from osfi_mrm.gaps.rules import analyze_model


def _inv(**kw):
    base = {"model_key": "c.s.m", "registered_model_name": "c.s.m", "champion_version": "1",
            "owner": "o", "model_type": "x", "endpoint_name": None,
            "registration_status": "registered"}
    base.update(kw)
    return base

def test_unregistered_yields_registration_info_not_monitoring_high():
    inv = _inv(model_key="c.s.exp:e", registered_model_name=None, champion_version=None,
               owner=None, model_type=None, registration_status="unregistered")
    dims = {f["dimension"]: f for f in analyze_model(inv, [], [])}
    assert dims["registration"]["severity"] == "info"
    assert dims["monitoring"]["severity"] == "info"      # no endpoint → not high
    assert "champion_alias" not in dims                   # not registered → n/a

def test_served_registered_no_monitoring_is_high():
    inv = _inv(endpoint_name="ep1")
    dims = {f["dimension"]: f for f in analyze_model(inv, [{"edge_type": "data", "target": "t"}], [])}
    assert dims["monitoring"]["severity"] == "high"

def test_registered_without_champion_warns():
    inv = _inv(champion_version=None)
    dims = {f["dimension"]: f for f in analyze_model(inv, [{"edge_type": "data", "target": "t"}],
                                                     [{"source": "monitor_profile"}])}
    assert dims["champion_alias"]["severity"] == "warn"

def test_agent_without_eval_is_high():
    inv = _inv(model_type="agent", endpoint_name="ep")
    snaps = [{"source": "monitor_profile"}]
    dims = {f["dimension"]: f for f in analyze_model(inv, [{"edge_type": "data", "target": "t"}], snaps)}
    assert dims["eval_evidence"]["severity"] == "high"

def test_missing_data_lineage_warns():
    dims = {f["dimension"]: f for f in analyze_model(_inv(), [], [{"source": "monitor_profile"}])}
    assert dims["data_lineage"]["severity"] == "warn"

def test_full_evidence_model_has_no_findings():
    inv = _inv(endpoint_name="ep")
    findings = analyze_model(inv,
        [{"edge_type": "data", "target": "t"}],
        [{"source": "monitor_profile"}])
    assert findings == []

def test_every_finding_has_required_keys():
    inv = _inv(model_key="c.s.exp:e", registered_model_name=None, champion_version=None,
               owner=None, model_type=None, registration_status="unregistered")
    for f in analyze_model(inv, [], []):
        assert set(f.keys()) == {"model_key", "dimension", "severity", "message", "detail",
                                 "rule_id", "guideline", "requirement"}
        assert f["guideline"] == "CA_OSFI_E-23_Model-Risk-Management_2027"
        assert f["severity"] in ("info", "warn", "high")
        assert f["model_key"] == "c.s.exp:e"


def test_registered_but_no_registry_anchor_warns():
    # registered_model_name None but NOT flagged unregistered → registration warn
    inv = _inv(registered_model_name=None, champion_version=None, registration_status="registered")
    dims = {f["dimension"]: f for f in analyze_model(inv, [{"edge_type": "data", "target": "t"}],
                                                     [{"source": "monitor_profile"}])}
    assert dims["registration"]["severity"] == "warn"

def test_registered_unserved_unmonitored_warns():
    # registered, no endpoint, no snapshots → monitoring warn (not high, not info)
    inv = _inv(endpoint_name=None)
    dims = {f["dimension"]: f for f in analyze_model(inv, [{"edge_type": "data", "target": "t"}], [])}
    assert dims["monitoring"]["severity"] == "warn"

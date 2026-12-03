import pytest

from osfi_mrm.harvest import harvest, readers
from osfi_mrm.harvest.attribution import declared_monitored_tables


def _mon(table):
    return {"table_name": table, "status": "ACTIVE", "profile_metrics_table": f"{table}_profile",
            "drift_metrics_table": f"{table}_drift", "problem_type": None}


def test_declared_monitored_tables_namespaced_first():
    assert declared_monitored_tables({"mrm_monitored_tables": "c.s.x, c.s.y"}, {
        "monitored_tables": "c.s.z"}) == ["c.s.x", "c.s.y"]
    assert declared_monitored_tables({}, None) == []


def _target(name, schema="s"):
    return {"kind": "registered", "catalog": "c", "schema": schema,
            "registered_model_name": name, "experiment_name": None, "experiment_id": "e",
            "run_id": "r", "use_case": name.rsplit(".", 1)[-1]}


MONITORED = {"c.s.pd_scored", "c.s.sim_outputs", "c.s.unrelated", "o.t.shared",
             "c.s.pd_inference_payload"}


@pytest.fixture
def patched(monkeypatch):
    calls = {"monitor_lookups": [], "endpoints": 0}
    declared = {"c.s.pd": "c.s.pd_scored", "c.s.sim": "c.s.sim_outputs, o.t.shared",
                "c.t.other": "o.t.shared, o.t.deleted"}

    def read_registry(client, name, w=None):
        return {"name": name, "champion_version": "1", "model_version": "1", "run_id": "r",
                "model_id": None, "source": None, "owner": "team",
                "tags": {"mrm_monitored_tables": declared.get(name, ""),
                         "mrm_risk_tier": "tier_1"},
                "version_tags": {"mrm_model_type": "classifier"}}

    def read_monitor(w, table):
        calls["monitor_lookups"].append(table)
        return _mon(table) if table in MONITORED else None

    def endpoint_index(w):
        calls["endpoints"] += 1
        return {"c.s.pd": "pd-endpoint"}

    def read_serving(w, ep):
        return {"name": ep, "ready": "READY", "entity_name": "c.s.pd", "entity_version": "1",
                "inference_table": "c.s.pd_inference_payload", "enabled": True} if ep else None

    monkeypatch.setattr(readers, "read_registry", read_registry)
    monkeypatch.setattr(readers, "read_run", lambda client, run_id: {
        "run_id": run_id, "experiment_id": "e", "params": {}, "metrics": {}, "tags": {},
        "dataset_inputs": []})
    monkeypatch.setattr(readers, "read_monitor", read_monitor)
    monkeypatch.setattr(readers, "endpoint_index", endpoint_index)
    monkeypatch.setattr(readers, "read_serving", read_serving)
    return calls


def test_two_models_same_schema_get_only_their_monitors(patched):
    out = harvest.harvest_targets(None, None, [_target("c.s.pd"), _target("c.s.sim")], "2026-01-01")
    assert [r["inventory"]["monitor_tables"] for r in out] == [
        ["c.s.pd_inference_payload", "c.s.pd_scored"], ["c.s.sim_outputs", "o.t.shared"]]
    assert patched == {"monitor_lookups": ["c.s.pd_inference_payload", "c.s.pd_scored",
                                           "c.s.sim_outputs", "o.t.shared"], "endpoints": 1}


def test_functions_come_from_resources_not_schema(patched):
    [rec] = harvest.harvest_targets(None, None, [_target("c.s.pd")], "2026-01-01")
    assert rec["inventory"]["uc_functions"] is None


def test_tag_metadata_lands_in_inventory(patched):
    [rec] = harvest.harvest_targets(None, None, [_target("c.s.pd")], "2026-01-01")
    inv = rec["inventory"]
    assert (inv["model_type"], inv["owner"], inv["use_case"]) == ("classifier", "team", "pd")
    assert inv["details"]["risk_tier"] == "tier_1"
    assert (inv["catalog"], inv["schema"]) == ("c", "s")


def test_monitor_lookups_are_cached_per_table_and_tolerate_missing_monitors(patched):
    out = harvest.harvest_targets(None, None, [_target("c.s.sim"), _target("c.t.other", "t")],
                                  "x")
    assert [r["inventory"]["monitor_tables"] for r in out] == [
        ["c.s.sim_outputs", "o.t.shared"], ["o.t.shared"]]
    assert patched["monitor_lookups"] == ["c.s.sim_outputs", "o.t.shared", "o.t.deleted"]


def test_model_without_monitored_candidates_has_no_monitors(patched):
    [rec] = harvest.harvest_targets(None, None, [_target("c.s.plain")], "x")
    assert rec["inventory"]["monitor_tables"] is None
    assert patched["monitor_lookups"] == []


def test_harvest_targets_empty_is_empty(patched):
    assert harvest.harvest_targets(None, None, [], "x") == []
    assert patched == {"monitor_lookups": [], "endpoints": 0}


def test_one_failing_target_does_not_abort_harvest(patched, monkeypatch, capsys):
    good = readers.read_registry

    def read_registry(client, name, w=None):
        if name == "c.s.bad":
            raise RuntimeError("artifact store unavailable")
        return good(client, name, w=w)

    monkeypatch.setattr(readers, "read_registry", read_registry)
    failures = []
    out = harvest.harvest_targets(None, None, [_target("c.s.pd"), _target("c.s.bad"),
                                               _target("c.s.sim")], "x", failures=failures)
    assert [r["inventory"]["model_key"] for r in out] == ["c.s.pd", "c.s.sim"]
    assert [(k, str(e)) for k, e in failures] == [("c.s.bad", "artifact store unavailable")]
    assert capsys.readouterr().out == (
        "WARNING: harvest skipped c.s.bad: RuntimeError: artifact store unavailable\n")


def test_experiment_only_harvest_failure_is_recorded_under_its_experiment(patched, monkeypatch):
    def read_run(client, run_id):
        raise RuntimeError("run unreadable")

    monkeypatch.setattr(readers, "read_run", read_run)
    t = {**_target("c.s.pd"), "kind": "unregistered", "registered_model_name": None,
         "experiment_name": "/x/claims", "experiment_id": "42",
         "model_key": "c.s.exp:claims@42"}
    failures = []
    assert harvest.harvest_targets(None, None, [t], "x", failures=failures) == []
    assert [k for k, _ in failures] == ["c.s.exp:claims@42", "experiment:42"]


def test_harvest_uses_the_discovered_model_key(patched, monkeypatch):
    monkeypatch.setattr(readers, "read_run", lambda client, run_id: {
        "run_id": run_id, "experiment_id": "42", "params": {}, "metrics": {},
        "tags": {"mrm_monitored_tables": "c.s.pd_scored"},
        "dataset_inputs": [{"name": "t", "delta_table_name": "c.s.claims",
                            "source_type": "delta", "context": "training"}]})

    class _Spark:
        catalog = type("C", (), {"tableExists": staticmethod(lambda name: True)})()

        def table(self, name):
            return type("T", (), {"count": lambda self: {"c.s.pd_scored_profile": 7,
                                                         "c.s.pd_scored_drift": 3}[name]})()

    t = {**_target("c.s.pd"), "kind": "unregistered", "registered_model_name": None,
         "experiment_name": "/x/claims", "experiment_id": "42", "model_key": "c.s.exp:claims@42"}
    [rec] = harvest.harvest_targets(None, None, [t], "2026-01-01T00:00:00", spark=_Spark())
    assert rec["inventory"]["model_key"] == "c.s.exp:claims@42"
    assert rec["edges"] == [
        {"model_key": "c.s.exp:claims@42", "edge_type": "data", "target": "c.s.claims",
         "provenance": "native", "context": "training", "harvested_at": "2026-01-01T00:00:00"}]
    assert [(s["model_key"], s["source"], s["metric_name"], s["metric_value"])
            for s in rec["snapshots"]] == [
        ("c.s.exp:claims@42", "monitor_profile", "profile_metrics_rows", 7.0),
        ("c.s.exp:claims@42", "monitor_drift", "drift_metrics_rows", 3.0)]


def test_liveness_skips_metric_tables_not_yet_created():
    from types import SimpleNamespace as NS

    from osfi_mrm.harvest.harvest import _liveness

    existing = {"c.s.t_profile_metrics": 7}
    spark = NS(catalog=NS(tableExists=lambda t: t in existing),
               table=lambda t: NS(count=lambda: existing[t]))
    snaps = _liveness(spark, [{"profile_metrics_table": "c.s.t_profile_metrics",
                               "drift_metrics_table": "c.s.t_drift_metrics"}])
    assert snaps == [{"source": "monitor_profile", "metrics": {"profile_metrics_rows": 7}}]
    assert _liveness(spark, [{"profile_metrics_table": "c.s.missing"}]) == []


def test_alerts_for_matches_tables_metric_tables_and_model_name():
    from osfi_mrm.harvest.harvest import alerts_for

    alerts = [
        {"id": "1", "name": "auc", "state": "TRIGGERED", "text": "SELECT * FROM C.S.PD_PROFILE_METRICS"},
        {"id": "2", "name": "vol", "state": "OK", "text": "select count(*) from c.s.payload"},
        {"id": "3", "name": "named", "state": "OK", "text": "Watches c.s.m for drift"},
        {"id": "4", "name": "other", "state": "TRIGGERED", "text": "select 1 from x.y.z"},
    ]
    got = alerts_for(alerts, ["c.s.m"], ["c.s.payload", None],
                     [{"profile_metrics_table": "c.s.pd_profile_metrics"}])
    assert [a["id"] for a in got] == ["1", "2", "3"]


def test_lifecycle_tags():
    from osfi_mrm.harvest.harvest import _lifecycle

    d = {}
    _lifecycle(d, {"mrm_status": "Decommissioned", "mrm_retain_until": "2028-12-31"},
               {"mrm_fallback": "models:/c.s.m_v1/1"})
    assert d == {"status": "decommissioned", "retain_until": "2028-12-31",
                 "fallback": "models:/c.s.m_v1/1"}
    d = {}
    _lifecycle(d, {})
    assert d == {"status": "active"}


def test_deployment_state_and_missing_documentation_by_tier():
    from osfi_mrm.harvest.harvest import _deployment, missing_documentation

    d = {}
    _deployment(d, {"deployment_job_id": 42, "deployment_state": {
        "run_state": "DEPLOYMENT_JOB_RUN_STATE_FAILED", "task": "approval"}})
    assert d == {"has_deployment_job": True, "deployment_job_id": "42",
                 "deployment_state": "failed", "deployment_task": "approval"}
    d = {}
    _deployment(d, {})
    assert d == {"has_deployment_job": False}
    doc = {"model_description": "x", "metrics": {"auc": 0.8}, "artifacts": {"signature": None}}
    assert missing_documentation(doc, "tier_3") == []
    assert set(missing_documentation(doc, "TIER_1")) == {
        "version_description", "notebook", "params", "signature", "data_dependencies"}
    assert missing_documentation(doc, None) is None
    assert missing_documentation(doc, "unknown_tier") is None


def test_data_fingerprint_changes_when_a_source_schema_changes():
    from types import SimpleNamespace as N

    from osfi_mrm.harvest.harvest import data_fingerprint

    cols = {"c.s.t": [N(name="a", type_text="int")]}
    w = N(tables=N(get=lambda t: N(columns=cols[t])))
    edges = [{"edge_type": "data", "target": "c.s.t"}, {"edge_type": "model", "target": "x"}]
    fp1 = data_fingerprint(w, edges, {})
    cols["c.s.t"] = [N(name="a", type_text="bigint")]
    fp2 = data_fingerprint(w, edges, {})
    assert fp1 and fp2 and fp1 != fp2
    assert data_fingerprint(w, [{"edge_type": "model", "target": "x"}], {}) is None

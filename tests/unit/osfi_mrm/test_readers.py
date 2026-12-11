import os
from types import SimpleNamespace as NS

from databricks.sdk.errors import NotFound
from databricks.sdk.service.catalog import TableInfo
from databricks.sdk.service.dataquality import (
    DataProfilingConfig,
    DataProfilingStatus,
    InferenceLogConfig,
    InferenceProblemType,
    Monitor,
)
from databricks.sdk.service.serving import (
    AiGatewayConfig,
    AiGatewayInferenceTableConfig,
    EndpointCoreConfigSummary,
    EndpointPendingConfig,
    EndpointState,
    EndpointStateConfigUpdate,
    EndpointStateReady,
    ServedEntityOutput,
    ServedEntitySpec,
    ServingEndpoint,
    ServingEndpointDetailed,
)

from osfi_mrm.harvest import readers


def test_registry_candidate_without_champion_carries_exact_version_evidence():
    from tests.unit.osfi_mrm.fakes import FakeClient, model_version

    name = "catalog.samples.model"
    version = model_version("2", "candidate-run", tags={"mrm_risk_tier": "tier_1"})
    version.user_id = "developer"
    version.model_id = "logged-model"
    version.source = "runs:/candidate-run/model"
    client = FakeClient(models={name: {"aliases": {"candidate": "2"}}},
                        versions={name: [version]})
    result = readers.read_registry(client, name)
    assert result["model_version"] == "2"
    assert result["champion_version"] is None
    assert result["run_id"] == "candidate-run"
    assert result["developer"] == "developer"
    assert result["version_tags"] == {"mrm_risk_tier": "tier_1"}
    assert result["model_id"] == "logged-model"


def test_registry_new_candidate_can_enter_review_while_champion_stays_served():
    from tests.unit.osfi_mrm.fakes import FakeClient, model_version

    name = "catalog.samples.model"
    client = FakeClient(models={name: {"aliases": {"champion": "1", "candidate": "2"}}},
                        versions={name: [model_version("1", "production-run"),
                                         model_version("2", "candidate-run")]})
    result = readers.read_registry(client, name)
    assert (result["model_version"], result["run_id"], result["champion_version"]) == (
        "2", "candidate-run", "1")


def test_registry_without_aliases_reads_latest_numeric_version():
    from tests.unit.osfi_mrm.fakes import FakeClient, model_version

    name = "catalog.samples.model"
    client = FakeClient(models={name: {}}, versions={name: [
        model_version("9", "old-run"), model_version("10", "latest-run")]})
    result = readers.read_registry(client, name)
    assert (result["model_version"], result["run_id"], result["champion_version"]) == (
        "10", "latest-run", None)

IN_PROGRESS = EndpointStateConfigUpdate.IN_PROGRESS
NOT_UPDATING = EndpointStateConfigUpdate.NOT_UPDATING


def _summary(name, *entities, update=NOT_UPDATING):
    config = (EndpointCoreConfigSummary(served_entities=[ServedEntitySpec(entity_name=e)
                                                         for e in entities])
              if entities else None)
    return ServingEndpoint(name=name, config=config, state=EndpointState(config_update=update))


def _first_rollout(name, entity, version="1"):
    return ServingEndpointDetailed(
        name=name, config=None,
        pending_config=EndpointPendingConfig(served_entities=[
            ServedEntityOutput(entity_name=entity, entity_version=version)]),
        state=EndpointState(config_update=IN_PROGRESS, ready=EndpointStateReady.NOT_READY),
        ai_gateway=AiGatewayConfig(inference_table_config=AiGatewayInferenceTableConfig(
            catalog_name="c", schema_name="s", table_name_prefix="pd", enabled=True)))


class _Endpoints:
    def __init__(self, listed, details=None):
        self.listed, self.details, self.gets = listed, details or {}, []

    def list(self):
        return list(self.listed)

    def get(self, name):
        self.gets.append(name)
        if name not in self.details:
            raise NotFound(name)
        return self.details[name]


def test_endpoint_index_includes_models_on_their_first_rollout():
    eps = _Endpoints([_summary("live", "c.s.a"), _summary("new", update=IN_PROGRESS),
                      _summary("also_a", "c.s.a")],
                     details={"new": _first_rollout("new", "c.s.pd")})
    assert readers.endpoint_index(NS(serving_endpoints=eps)) == {"c.s.a": "live",
                                                                 "c.s.pd": "new"}
    assert eps.gets == ["new"]


def test_endpoint_index_skips_endpoint_deleted_before_get():
    eps = _Endpoints([_summary("gone", update=IN_PROGRESS), _summary("live", "c.s.a")])
    assert readers.endpoint_index(NS(serving_endpoints=eps)) == {"c.s.a": "live"}


def test_read_serving_falls_back_to_pending_config():
    eps = _Endpoints([], details={"new": _first_rollout("new", "c.s.pd", "3")})
    assert readers.read_serving(NS(serving_endpoints=eps), "new") == {
        "name": "new", "ready": "EndpointStateReady.NOT_READY", "entity_name": "c.s.pd",
        "entity_version": "3", "inference_table": "c.s.pd_payload", "enabled": True,
        "deployed_at": None,
        "security": {"guardrails": False, "pii_guardrail": False, "rate_limited": False,
                     "inference_logging": True, "broad_access": None, "external_provider": None}}


def test_read_serving_prefers_live_config_over_pending():
    detail = ServingEndpointDetailed(
        name="x",
        config=EndpointCoreConfigSummary(served_entities=[
            ServedEntitySpec(entity_name="c.s.pd", entity_version="2")]),
        pending_config=EndpointPendingConfig(served_entities=[
            ServedEntityOutput(entity_name="c.s.pd", entity_version="3")]),
        state=EndpointState(config_update=IN_PROGRESS, ready=EndpointStateReady.READY))
    out = readers.read_serving(NS(serving_endpoints=_Endpoints([], {"x": detail})), "x")
    assert (out["entity_name"], out["entity_version"], out["inference_table"]) == (
        "c.s.pd", "2", None)


def test_read_run_skips_dataset_inputs_with_undecodable_source():
    def ds(name, source):
        return NS(dataset=NS(name=name, source=source, source_type="delta"), tags=[])

    run = NS(info=NS(experiment_id="e1"), data=NS(params={}, metrics={}, tags={}),
             inputs=NS(dataset_inputs=[ds("bad", "{oops"), ds("list", "[1]"),
                                       ds("good", '{"delta_table_name": "c.s.t"}')]))
    out = readers.read_run(NS(get_run=lambda run_id: run), "r1")
    assert out["dataset_inputs"] == [
        {"name": "good", "delta_table_name": "c.s.t", "source_type": "delta", "context": None}]


def _dq_w(monitors, missing_tables=()):
    """WorkspaceClient fake: tables.get -> TableInfo, data_quality.get_monitor -> Monitor."""
    calls = []

    def table_get(full_name):
        calls.append(("tables.get", full_name))
        if full_name in missing_tables:
            raise NotFound(full_name)
        return TableInfo(full_name=full_name, table_id=f"id-{full_name}")

    def get_monitor(object_type, object_id):
        calls.append(("get_monitor", object_type, object_id))
        if object_id not in monitors:
            raise NotFound("no monitor")
        return monitors[object_id]

    return NS(tables=NS(get=table_get), data_quality=NS(get_monitor=get_monitor)), calls


def _monitor(table, inference=False):
    return Monitor(object_type="table", object_id=f"id-{table}",
                   data_profiling_config=DataProfilingConfig(
                       output_schema_id="sid", status=DataProfilingStatus.DATA_PROFILING_STATUS_ACTIVE,
                       profile_metrics_table_name=f"{table}_profile_metrics",
                       drift_metrics_table_name=f"{table}_drift_metrics",
                       inference_log=InferenceLogConfig(
                           problem_type=InferenceProblemType.INFERENCE_PROBLEM_TYPE_CLASSIFICATION,
                           prediction_column="p", timestamp_column="t", model_id_column="m",
                           granularities=[]) if inference else None))


def test_read_monitor_gets_the_monitor_of_a_table_in_any_schema():
    w, calls = _dq_w({"id-o.t.scored": _monitor("o.t.scored", inference=True)})
    assert readers.read_monitor(w, "o.t.scored") == {
        "table_name": "o.t.scored",
        "status": "DataProfilingStatus.DATA_PROFILING_STATUS_ACTIVE",
        "profile_metrics_table": "o.t.scored_profile_metrics",
        "drift_metrics_table": "o.t.scored_drift_metrics",
        "problem_type": "InferenceProblemType.INFERENCE_PROBLEM_TYPE_CLASSIFICATION"}
    assert calls == [("tables.get", "o.t.scored"), ("get_monitor", "table", "id-o.t.scored")]


def test_read_monitor_none_for_unmonitored_or_missing_table():
    w, calls = _dq_w({}, missing_tables={"c.s.gone"})
    assert readers.read_monitor(w, "c.s.plain") is None
    assert readers.read_monitor(w, "c.s.gone") is None
    assert calls == [("tables.get", "c.s.plain"), ("get_monitor", "table", "id-c.s.plain"),
                     ("tables.get", "c.s.gone")]


def test_read_resources_cleans_up_downloaded_artifact(monkeypatch, tmp_path):
    # read_resources must not leave the per-model temp dir behind on the driver.
    captured = {}

    def fake_download(artifact_uri, dst_path):
        captured["dst_path"] = dst_path
        assert os.path.isdir(dst_path)
        with open(os.path.join(dst_path, "MLmodel"), "w") as fh:
            fh.write("resources:\n  serving_endpoints:\n  - name: ep\n")
        return dst_path

    monkeypatch.setattr(readers.mlflow.artifacts, "download_artifacts", fake_download)

    out = readers.read_resources(client=None, model_id="m-abc")

    assert out == {"serving_endpoints": [{"name": "ep"}]}
    assert not os.path.exists(captured["dst_path"])  # TemporaryDirectory removed it



def test_read_serving_reports_deployment_time_from_config_update():
    from types import SimpleNamespace as N

    ep = N(config=N(served_entities=[N(entity_name="c.s.m", entity_version="2")]),
           pending_config=None, ai_gateway=None, state=N(ready="READY"),
           last_updated_timestamp=1796083200000, creation_timestamp=1700000000000)
    eps = N(get=lambda name: ep)
    out = readers.read_serving(N(serving_endpoints=eps), "ep")
    assert out["deployed_at"] == "2026-12-01T00:00:00+00:00"


def test_appendix1_fields_prefer_tags_and_never_guess_origin():
    from osfi_mrm.harvest.harvest import _appendix1

    d = {}
    _appendix1(d, {"developer": "maker-one"}, {"user_id": "run-one"},
               {"deployed_at": "2026-12-01T00:00:00+00:00"}, {}, {}, {})
    assert d == {"developer": "maker-one", "deployed_at": "2026-12-01T00:00:00+00:00"}
    d = {}
    _appendix1(d, None, {"user_id": "run-one"}, None,
               {"mrm_model_origin": "Vendor", "mrm_deployed_on": "2026-11-30"}, {}, {})
    assert d == {"developer": "run-one", "origin": "vendor", "deployed_at": "2026-11-30"}
    d = {}
    _appendix1(d, None, None, None, {"mrm_model_origin": "partner"}, {"mrm_developer": "team-a"})
    assert d == {"developer": "team-a", "origin": "other:partner"}



def test_security_evidence_reads_guardrails_access_and_provider():
    from types import SimpleNamespace as N

    gw = N(guardrails=N(input=N(safety=True, pii=N(behavior="BLOCK"), invalid_keywords=None,
                                 valid_topics=None), output=None),
           rate_limits=[N(calls=10)], inference_table_config=None)
    acl = N(access_control_list=[N(group_name="users", user_name=None)])
    w = N(serving_endpoints=N(get_permissions=lambda i: acl))
    out = readers._security(w, N(id="e1"), gw, N(external_model=N(provider="openai")), False)
    assert out == {"guardrails": True, "pii_guardrail": True, "rate_limited": True,
                   "inference_logging": False, "broad_access": True, "external_provider": "openai"}

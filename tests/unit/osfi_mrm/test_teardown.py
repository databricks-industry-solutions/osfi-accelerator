from types import SimpleNamespace as NS

import pytest
from databricks.sdk.errors import NotFound, PermissionDenied
from databricks.sdk.service.serving import (
    EndpointCoreConfigOutput,
    EndpointCoreConfigSummary,
    EndpointPendingConfig,
    EndpointState,
    EndpointStateConfigUpdate,
    ServedEntityOutput,
    ServedEntitySpec,
    ServingEndpoint,
    ServingEndpointDetailed,
)

from osfi_mrm.config import Scope, Settings
from osfi_mrm.teardown import endpoints_serving, run_teardown

S = Settings("c", "reg", "smp", (Scope("c", "smp"),), "llm")
SPACE = "cd" * 16  # a valid 32-hex Genie space id, built at runtime
BUNDLE_DIR = "/Workspace/Shared/.bundle/osfi-mrm/dev/files"


def _entities(names):
    return [ServedEntitySpec(entity_name=e) for e in names]


def _ep(name, *entities, updating=False):
    """A ``serving_endpoints.list()`` item: ServingEndpoint has no pending_config."""
    update = (EndpointStateConfigUpdate.IN_PROGRESS if updating
              else EndpointStateConfigUpdate.NOT_UPDATING)
    config = EndpointCoreConfigSummary(served_entities=_entities(entities)) if entities else None
    return ServingEndpoint(name=name, config=config, state=EndpointState(config_update=update))


class _Endpoints:
    """serving_endpoints fake: list() summaries, get() details, recorded deletes."""

    def __init__(self, listed, details=None, delete_errors=None):
        self.listed, self.details = listed, details or {}
        self.delete_errors = delete_errors or {}
        self.gets, self.deleted = [], []

    def list(self):
        return list(self.listed)

    def get(self, name):
        self.gets.append(name)
        if name not in self.details:
            raise NotFound(name)
        return self.details[name]

    def delete(self, name):
        if name in self.delete_errors:
            raise self.delete_errors[name]
        self.deleted.append(name)


def _first_rollout(name, *entities):
    return ServingEndpointDetailed(
        name=name, config=None,
        pending_config=EndpointPendingConfig(served_entities=_entities(entities)),
        state=EndpointState(config_update=EndpointStateConfigUpdate.IN_PROGRESS))


def test_endpoints_serving_matches_schema_prefix_only():
    eps = _Endpoints([_ep("a", "c.smp.pd"), _ep("b", "c.smpx.pd"), _ep("c", "other"), _ep("d"),
                      _ep("e", "c.reg.mrm_assistant", "c.smp.x")])
    assert endpoints_serving(NS(serving_endpoints=eps), {"c.smp", "c.reg"}) == ["a", "e"]
    assert eps.gets == ["d"]  # only the entity-less summary is re-read


def test_endpoints_serving_reads_pending_config_on_first_rollout():
    eps = _Endpoints([_ep("asst", updating=True), _ep("pd", "c.smp.pd")],
                     details={"asst": _first_rollout("asst", "c.reg.mrm_assistant")})
    assert endpoints_serving(NS(serving_endpoints=eps), {"c.reg"}) == ["asst"]
    assert eps.gets == ["asst"]


def test_endpoints_serving_unions_config_and_pending_config_while_updating():
    detail = ServingEndpointDetailed(
        name="x", config=EndpointCoreConfigOutput(served_entities=[
            ServedEntityOutput(entity_name="o.t.old")]),
        pending_config=EndpointPendingConfig(served_entities=_entities(["c.smp.new"])),
        state=EndpointState(config_update=EndpointStateConfigUpdate.IN_PROGRESS))
    eps = _Endpoints([_ep("x", "o.t.old", updating=True)], details={"x": detail})
    assert endpoints_serving(NS(serving_endpoints=eps), {"c.smp"}) == ["x"]
    assert endpoints_serving(NS(serving_endpoints=eps), {"o.t"}) == ["x"]
    assert eps.gets == ["x", "x"]


def test_endpoints_serving_tolerates_endpoint_deleted_between_list_and_get():
    eps = _Endpoints([_ep("gone", updating=True)])
    assert endpoints_serving(NS(serving_endpoints=eps), {"c.smp"}) == []


class _W:
    def __init__(self, ws_raises=False, managed=("c.smp", "c.reg"), missing=(), tables_raise=False,
                 space_id=None, space_missing=False, listed=None, details=None,
                 delete_errors=None):
        props = {fq: {"osfi_mrm.managed": "true"} for fq in managed}
        if space_id and "c.reg" in props:
            props["c.reg"]["osfi_mrm.genie_space_id"] = space_id
        self.api_calls = []

        def api_do(method, path):
            self.api_calls.append((method, path))
            if space_missing:
                raise NotFound("gone")

        self.api_client = NS(do=api_do)

        self.schema_gets = []

        def schema_get(full_name):
            self.schema_gets.append(full_name)
            if full_name in missing:
                raise NotFound("gone")
            return NS(properties=props.get(full_name))

        self.schemas = NS(get=schema_get)
        self.monitor_deletes, self.ws_deletes = [], []
        self.serving_endpoints = _Endpoints(
            listed if listed is not None else [_ep("pd", "c.smp.pd"), _ep("keep", "x.y.z")],
            details, delete_errors)
        self.deleted = self.serving_endpoints.deleted
        tables = {"smp": [NS(table_id="t1"), NS(table_id="t2")], "reg": [NS(table_id="t3")]}
        def list_tables(catalog_name, schema_name):
            if tables_raise:
                raise NotFound("schema gone")
            return tables.get(schema_name, [])

        self.tables = NS(list=list_tables)

        def delete_monitor(object_type, object_id):
            if object_id == "t2":
                raise NotFound("no monitor")
            self.monitor_deletes.append(object_id)

        def ws_delete(path, recursive):
            if ws_raises:
                raise NotFound("missing dir")
            self.ws_deletes.append(path)

        self.data_quality = NS(delete_monitor=delete_monitor)
        self.workspace = NS(delete=ws_delete)


class _Spark:
    def __init__(self):
        self.statements = []

    def sql(self, stmt):
        self.statements.append(stmt)


def test_run_teardown_deletes_only_owned_resources():
    w, spark = _W(), _Spark()
    out = run_teardown(w, spark, S, "/Workspace/Shared/.bundle/osfi-mrm/dev", drop_schemas=True)
    assert out == {"endpoints": ["pd"], "monitors": 2, "schemas_dropped": ["c.smp", "c.reg"],
                   "genie_space": None}
    assert w.deleted == ["pd"]
    assert w.monitor_deletes == ["t1", "t3"]
    assert w.ws_deletes == ["/Workspace/Shared/.bundle/osfi-mrm/dev/experiments",
                            "/Workspace/Shared/.bundle/osfi-mrm/dev/monitoring"]
    assert spark.statements == ["DROP SCHEMA IF EXISTS c.smp CASCADE",
                                "DROP SCHEMA IF EXISTS c.reg CASCADE"]


def test_run_teardown_never_drops_an_external_evidence_packs():
    ext = Settings("c", "reg", "smp", (Scope("c", "smp"),), "llm",
                   evidence_packs_source="pub.signoff.evidence_packs")
    w, spark = _W(), _Spark()
    out = run_teardown(w, spark, ext, BUNDLE_DIR, drop_schemas=True)
    assert out["schemas_dropped"] == ["c.smp", "c.reg"]
    assert not any("pub." in s or "evidence_packs" in s for s in spark.statements)
    # A source configured inside one of the accelerator's schemas keeps that schema.
    inside = Settings("c", "reg", "smp", (Scope("c", "smp"),), "llm",
                      evidence_packs_source="c.smp.evidence_packs")
    w, spark = _W(), _Spark()
    out = run_teardown(w, spark, inside, BUNDLE_DIR, drop_schemas=True)
    assert out["schemas_dropped"] == ["c.reg"]
    assert spark.statements == ["DROP SCHEMA IF EXISTS c.reg CASCADE"]


def test_run_teardown_keep_schemas():
    w, spark = _W(), _Spark()
    assert run_teardown(w, spark, S, "", drop_schemas=False)["schemas_dropped"] == []
    assert spark.statements == [] and w.ws_deletes == []


def test_run_teardown_tolerates_missing_workspace_dirs():
    w, spark = _W(ws_raises=True), _Spark()
    out = run_teardown(w, spark, S, BUNDLE_DIR, drop_schemas=True)
    assert out["schemas_dropped"] == ["c.smp", "c.reg"]
    assert len(spark.statements) == 2


def test_run_teardown_skips_unmanaged_schema():
    w, spark = _W(managed=("c.reg",)), _Spark()
    out = run_teardown(w, spark, S, "", drop_schemas=True)
    assert out == {"endpoints": [], "monitors": 1,
                   "schemas_dropped": ["c.reg"], "genie_space": None}
    assert w.deleted == [] and w.monitor_deletes == ["t3"]
    assert spark.statements == ["DROP SCHEMA IF EXISTS c.reg CASCADE"]


def test_run_teardown_skips_missing_schema():
    w, spark = _W(managed=("c.reg",), missing=("c.smp",)), _Spark()
    out = run_teardown(w, spark, S, "", drop_schemas=True)
    assert out["schemas_dropped"] == ["c.reg"]


def test_run_teardown_is_idempotent_when_listing_raises():
    w, spark = _W(tables_raise=True), _Spark()
    out = run_teardown(w, spark, S, "", drop_schemas=True)
    assert out["monitors"] == 0 and out["schemas_dropped"] == ["c.smp", "c.reg"]


def test_run_teardown_deletes_recorded_genie_space_before_drop():
    w, spark = _W(space_id=SPACE), _Spark()
    out = run_teardown(w, spark, S, "", drop_schemas=True)
    assert out["genie_space"] == SPACE
    assert w.api_calls == [("DELETE", f"/api/2.0/genie/spaces/{SPACE}")]


def test_run_teardown_no_genie_call_without_record_or_managed_registry():
    w = _W()
    assert run_teardown(w, _Spark(), S, "", drop_schemas=True)["genie_space"] is None
    assert w.api_calls == []
    w = _W(managed=("c.smp",), space_id=SPACE)
    assert run_teardown(w, _Spark(), S, "", drop_schemas=True)["genie_space"] is None
    assert w.api_calls == []


def test_run_teardown_tolerates_already_deleted_genie_space():
    w = _W(space_id=SPACE, space_missing=True)
    out = run_teardown(w, _Spark(), S, "", drop_schemas=True)
    assert out["genie_space"] is None and out["schemas_dropped"] == ["c.smp", "c.reg"]


def test_run_teardown_deletes_assistant_endpoint_on_first_rollout():
    w = _W(listed=[_ep("asst", updating=True)],
           details={"asst": _first_rollout("asst", "c.reg.mrm_assistant")})
    out = run_teardown(w, _Spark(), S, "", drop_schemas=False)
    assert out["endpoints"] == ["asst"]
    assert w.deleted == ["asst"]


def test_run_teardown_keeps_schemas_when_an_endpoint_delete_fails():
    w, spark = _W(listed=[_ep("a", "c.smp.a"), _ep("b", "c.smp.b"), _ep("g", "c.smp.g")],
                  delete_errors={"a": PermissionDenied("no CAN_MANAGE"), "g": NotFound("gone")}), \
        _Spark()
    with pytest.raises(RuntimeError, match="a: no CAN_MANAGE"):
        run_teardown(w, spark, S, "/Workspace/Shared/.bundle/osfi-mrm/dev", drop_schemas=True)
    assert w.deleted == ["b"]  # the loop finished before raising
    assert spark.statements == []
    assert w.ws_deletes == []


def test_run_teardown_skips_workspace_dirs_outside_a_bundle_folder(capsys):
    w, spark = _W(), _Spark()
    out = run_teardown(w, spark, S, "/Workspace/Shared", drop_schemas=True)
    assert w.ws_deletes == []
    assert out["schemas_dropped"] == ["c.smp", "c.reg"]
    assert capsys.readouterr().out.splitlines()[-1] == (
        "WARNING: not deleting workspace folders under '/Workspace/Shared': "
        "not a bundle folder (no '/.bundle/')")


def test_run_teardown_skips_workspace_dirs_without_a_managed_schema(capsys):
    w, spark = _W(managed=()), _Spark()
    out = run_teardown(w, spark, S, BUNDLE_DIR, drop_schemas=True)
    assert w.ws_deletes == []
    assert out["schemas_dropped"] == []
    assert capsys.readouterr().out.splitlines()[-1] == (
        f"WARNING: not deleting workspace folders under '{BUNDLE_DIR}': "
        "no accelerator-managed schema found")


def test_run_teardown_deletes_bundle_workspace_dirs_with_a_managed_schema():
    w = _W(managed=("c.reg",))
    run_teardown(w, _Spark(), S, BUNDLE_DIR, drop_schemas=True)
    assert w.ws_deletes == [f"{BUNDLE_DIR}/experiments", f"{BUNDLE_DIR}/monitoring"]


def test_run_teardown_ignores_a_malformed_recorded_genie_space_id():
    w = _W(space_id="../../workspace/delete")
    out = run_teardown(w, _Spark(), S, "", drop_schemas=True)
    assert out["genie_space"] is None
    assert w.api_calls == []


def test_run_teardown_reads_each_schema_once():
    w = _W(space_id=SPACE)
    out = run_teardown(w, _Spark(), S, "", drop_schemas=False)
    assert out["genie_space"] == SPACE
    assert w.schema_gets == ["c.smp", "c.reg"]

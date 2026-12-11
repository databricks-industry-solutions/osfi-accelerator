from types import SimpleNamespace as NS

import pytest

from osfi_mrm.config import Scope
from osfi_mrm.discovery.combine import discover, union_targets
from osfi_mrm.discovery.experiments import discover_experiment_models, experiment_location
from osfi_mrm.discovery.registered import discover_registered, schemas_in_scope

from .fakes import FakeClient, FakeW, experiment, model_version, run

KEYS = {"kind", "catalog", "schema", "registered_model_name", "experiment_name",
        "experiment_id", "run_id", "use_case"}


def test_catalog_scope_lists_all_schemas_except_information_schema():
    w = FakeW(schemas={"c": ["b", "information_schema", "a"]})
    assert schemas_in_scope(w, Scope("c")) == ["a", "b"]
    assert schemas_in_scope(w, Scope("c", "only")) == ["only"]
    assert schemas_in_scope(FakeW(), Scope("empty")) == []


def test_discover_registered_uses_champion_and_use_case_tag():
    client = FakeClient(
        models={"c.s.pd": {"tags": {"mrm_use_case": "credit_pd"}, "aliases": {"champion": "2"}}},
        versions={"c.s.pd": [model_version(1, "r1"), model_version(2, "r2")]},
        runs={"r2": run("r2", "e9")},
    )
    w = FakeW(uc_models={("c", "s"): ["c.s.pd"]})
    [t] = discover_registered(client, w, Scope("c", "s"))
    assert set(t) == KEYS
    assert (t["kind"], t["catalog"], t["schema"]) == ("registered", "c", "s")
    assert (t["registered_model_name"], t["run_id"], t["experiment_id"]) == ("c.s.pd", "r2", "e9")
    assert t["use_case"] == "credit_pd"
    assert t["experiment_name"] is None


def test_discover_registered_falls_back_to_latest_version_and_name():
    client = FakeClient(
        models={"c.s.sev": {"tags": {}, "aliases": {}}},
        versions={"c.s.sev": [model_version(3, "r3"), model_version(10, "r10")]},
        runs={"r10": run("r10", "e1")},
    )
    [t] = discover_registered(client, FakeW(uc_models={("c", "s"): ["c.s.sev"]}), Scope("c", "s"))
    assert (t["run_id"], t["use_case"]) == ("r10", "sev")


def test_discover_registered_selects_candidate_run_before_existing_champion():
    client = FakeClient(
        models={"c.s.pd": {"aliases": {"candidate": "2", "champion": "1"}}},
        versions={"c.s.pd": [model_version(1, "r1"), model_version(2, "r2")]},
        runs={"r1": run("r1", "e1"), "r2": run("r2", "e2")},
    )
    [target] = discover_registered(client, FakeW(uc_models={("c", "s"): ["c.s.pd"]}),
                                   Scope("c", "s"))
    assert (target["run_id"], target["experiment_id"]) == ("r2", "e2")


def test_discover_registered_model_without_versions():
    client = FakeClient(models={"c.s.m": {"tags": {}, "aliases": {}}}, versions={})
    [t] = discover_registered(client, FakeW(uc_models={("c", "s"): ["c.s.m"]}), Scope("c", "s"))
    assert (t["run_id"], t["experiment_id"]) == (None, None)


def test_discover_registered_skips_excluded():
    client = FakeClient(models={"c.s.x": {"tags": {"mrm_exclude": "true"}, "aliases": {}}})
    w = FakeW(uc_models={("c", "s"): ["c.s.x"]})
    assert discover_registered(client, w, Scope("c", "s")) == []


def test_discover_empty_scope_returns_empty():
    assert discover(FakeClient(), FakeW(schemas={"c": []}), [Scope("c")]) == []
    assert discover(FakeClient(), FakeW(), []) == []


def test_experiment_location_precedence():
    assert experiment_location({}, {"mrm_schema": "c.s"}, ["x.y.t"]) == ("c", "s")
    assert experiment_location({"mrm_schema": "c.e"}, {}, ["x.y.t"]) == ("c", "e")
    assert experiment_location({}, {}, ["x.y.t", "p.q.r"]) == ("x", "y")
    assert experiment_location({}, {"mrm_schema": "bad"}, []) is None
    assert experiment_location({}, {}, ["two.parts"]) is None


def test_discover_experiment_models_filters_scope_and_exclusion():
    client = FakeClient(
        experiments=[
            experiment("e1", "/x/claims_glm", {"mrm_in_scope": "true"}),
            experiment("e2", "/x/other", {"mrm_in_scope": "true"}),
            experiment("e3", "/x/excluded", {"mrm_in_scope": "true", "mrm_exclude": "true"}),
        ],
        runs={
            "r1": run("r1", "e1", tags={"mrm_use_case": "claims"}, tables=["c.s.claims"]),
            "r2": run("r2", "e2", tables=["c.elsewhere.t"]),
            "r3": run("r3", "e3", tables=["c.s.t"]),
        },
    )
    [t] = discover_experiment_models(client, [Scope("c", "s")])
    assert client.experiment_filters == ["tags.`mrm_in_scope` = 'true'"]
    assert set(t) == KEYS
    assert (t["kind"], t["catalog"], t["schema"]) == ("unregistered", "c", "s")
    assert (t["experiment_name"], t["experiment_id"], t["run_id"]) == ("/x/claims_glm", "e1", "r1")
    assert t["use_case"] == "claims"
    assert t["registered_model_name"] is None


def test_experiment_without_finished_run_is_skipped():
    client = FakeClient(
        experiments=[experiment("e1", "/x/a", {"mrm_in_scope": "true"})],
        runs={"r1": run("r1", "e1", tables=["c.s.t"], status="RUNNING")},
    )
    assert discover_experiment_models(client, [Scope("c")]) == []


def _t(kind, run_id, experiment_id, name=None):
    return {"kind": kind, "catalog": "c", "schema": "s", "registered_model_name": name,
            "experiment_name": None if name else f"/x/{run_id}", "experiment_id": experiment_id,
            "run_id": run_id, "use_case": "u"}


def test_union_dedupes_by_run_and_experiment():
    reg = [_t("registered", "r1", "e1", "c.s.m")]
    exp = [_t("unregistered", "r1", "e7"),   # same run as a registered model
           _t("unregistered", "r9", "e1"),   # same experiment as a registered model
           _t("unregistered", "r5", "e5")]   # genuinely experiment-only
    out = union_targets(reg, exp)
    assert [(t["kind"], t["run_id"]) for t in out] == [("registered", "r1"), ("unregistered", "r5")]


def test_overlapping_scopes_dedupe_registered():
    client = FakeClient(models={"c.s.m": {"tags": {}, "aliases": {}}})
    w = FakeW(schemas={"c": ["s"]}, uc_models={("c", "s"): ["c.s.m"]})
    out = discover(client, w, [Scope("c"), Scope("c", "s")])
    assert [t["registered_model_name"] for t in out] == ["c.s.m"]


class _Boom(FakeClient):
    """FakeClient whose get_registered_model fails for the names in *broken*."""

    def __init__(self, broken=(), **kw):
        super().__init__(**kw)
        self.broken = set(broken)

    def get_registered_model(self, name):
        if name in self.broken:
            raise RuntimeError(f"cannot read {name}")
        return super().get_registered_model(name)


def test_one_bad_registered_model_does_not_abort_discovery(capsys):
    client = _Boom(broken={"c.s.bad"},
                   models={"c.s.a": {"tags": {}, "aliases": {}}, "c.s.z": {"tags": {}, "aliases": {}}})
    w = FakeW(uc_models={("c", "s"): ["c.s.a", "c.s.bad", "c.s.z"]})
    failures = []
    out = discover_registered(client, w, Scope("c", "s"), failures)
    assert [t["registered_model_name"] for t in out] == ["c.s.a", "c.s.z"]
    assert [(k, str(e)) for k, e in failures] == [("c.s.bad", "cannot read c.s.bad")]
    assert capsys.readouterr().out == (
        "WARNING: discovery skipped c.s.bad: RuntimeError: cannot read c.s.bad\n")


def test_unlistable_schema_is_a_schema_failure():
    class W(FakeW):
        def __init__(self):
            super().__init__(schemas={"c": ["bad", "ok"]}, uc_models={("c", "ok"): ["c.ok.m"]})
            inner = self.registered_models.list

            def listing(catalog_name, schema_name):
                if schema_name == "bad":
                    raise PermissionError("no USE SCHEMA")
                return inner(catalog_name=catalog_name, schema_name=schema_name)

            self.registered_models = type(self.registered_models)(list=listing)

    client = FakeClient(models={"c.ok.m": {"tags": {}, "aliases": {}}})
    failures = []
    out = discover_registered(client, W(), Scope("c"), failures)
    assert [t["registered_model_name"] for t in out] == ["c.ok.m"]
    assert [k for k, _ in failures] == ["schema:c.bad"]


def test_unlistable_catalog_is_a_scope_failure():
    class W(FakeW):
        def __init__(self):
            super().__init__()

            def listing(catalog_name):
                raise PermissionError("no USE CATALOG")

            self.schemas = type(self.schemas)(list=listing)

    failures = []
    assert discover(FakeClient(), W(), [Scope("c")], failures) == []
    assert [k for k, _ in failures] == ["scope:c"]


def test_model_name_with_quote_is_rejected_not_interpolated():
    client = FakeClient(models={"c.s.o'x": {"tags": {}, "aliases": {}}})
    failures = []
    out = discover_registered(client, FakeW(uc_models={("c", "s"): ["c.s.o'x"]}),
                              Scope("c", "s"), failures)
    assert out == []
    assert [(k, str(e)) for k, e in failures] == [
        ("c.s.o'x", "unsupported character in model name: \"c.s.o'x\"")]


def test_bad_dataset_source_json_is_skipped():
    bad = run("r1", "e1", tables=["c.s.t"])
    bad.inputs.dataset_inputs.insert(0, NS(dataset=NS(name="x", source="{not json",
                                                      source_type="delta"), tags=[]))
    client = FakeClient(experiments=[experiment("e1", "/x/a", {"mrm_in_scope": "true"})],
                        runs={"r1": bad})
    [t] = discover_experiment_models(client, [Scope("c")])
    assert (t["catalog"], t["schema"]) == ("c", "s")


def test_experiment_location_rejects_non_identifier_parts():
    with pytest.raises(ValueError, match="invalid mrm_schema catalog: 'c-1'"):
        experiment_location({}, {"mrm_schema": "c-1.s"}, [])
    with pytest.raises(ValueError, match="invalid input table schema: 's;drop'"):
        experiment_location({}, {}, ["c.s;drop.t"])


def test_one_bad_experiment_does_not_abort_discovery(capsys):
    client = FakeClient(
        experiments=[experiment("e1", "/x/bad", {"mrm_in_scope": "true"}),
                     experiment("e2", "/x/good", {"mrm_in_scope": "true"})],
        runs={"r1": run("r1", "e1", tags={"mrm_schema": "c.s-x"}),
              "r2": run("r2", "e2", tables=["c.s.t"])},
    )
    failures = []
    [t] = discover_experiment_models(client, [Scope("c")], failures)
    assert t["experiment_id"] == "e2"
    assert [(k, str(e)) for k, e in failures] == [
        ("experiment:e1", "invalid mrm_schema schema: 's-x'")]
    assert capsys.readouterr().out == (
        "WARNING: discovery skipped experiment e1 (/x/bad): "
        "ValueError: invalid mrm_schema schema: 's-x'\n")


def test_discover_assigns_model_keys():
    client = FakeClient(
        models={"c.s.m": {"tags": {}, "aliases": {}}},
        experiments=[experiment("e5", "/x/claims", {"mrm_in_scope": "true"})],
        runs={"r5": run("r5", "e5", tables=["c.s.t"])},
    )
    out = discover(client, FakeW(uc_models={("c", "s"): ["c.s.m"]}), [Scope("c", "s")])
    assert [t["model_key"] for t in out] == ["c.s.m", "c.s.exp:claims@e5"]


def test_experiment_keys_always_carry_the_experiment_id():
    client = FakeClient(
        experiments=[experiment("11", "/Shared/team_a/claims", {"mrm_in_scope": "true"}),
                     experiment("22", "/Shared/team_b/claims", {"mrm_in_scope": "true"}),
                     experiment("33", "/Shared/team_b/other", {"mrm_in_scope": "true"}),
                     experiment("44", "/Shared/team_c/claims", {"mrm_in_scope": "true"})],
        runs={"r1": run("r1", "11", tables=["c.s.t"]), "r2": run("r2", "22", tables=["c.s.t"]),
              "r3": run("r3", "33", tables=["c.s.t"]),
              "r4": run("r4", "44", tables=["c.elsewhere.t"])},
    )
    out = discover(client, FakeW(schemas={"c": []}), [Scope("c")])
    assert [t["model_key"] for t in out] == [
        "c.s.exp:claims@11", "c.s.exp:claims@22", "c.s.exp:other@33",
        "c.elsewhere.exp:claims@44"]


def _opted(n):
    return [experiment(f"e{i}", f"/Shared/x/m{i}", {"mrm_in_scope": "true"}) for i in range(n)]


def _runs(n):
    return {f"r{i}": run(f"r{i}", f"e{i}", tables=["c.s.t"]) for i in range(n)}


def test_search_experiments_is_paged_to_the_end():
    client = FakeClient(experiments=_opted(5), runs=_runs(5), page_size=2)
    out = discover_experiment_models(client, [Scope("c")])
    assert [t["experiment_id"] for t in out] == ["e0", "e1", "e2", "e3", "e4"]
    assert client.page_tokens == [None, "1", "2"]
    assert client.experiment_filters == ["tags.`mrm_in_scope` = 'true'"] * 3


def test_search_experiments_failure_is_recorded_and_keeps_earlier_pages(capsys):
    client = FakeClient(experiments=_opted(5), runs=_runs(5), page_size=2, fail_on_page=1)
    failures = []
    out = discover_experiment_models(client, [Scope("c")], failures)
    assert [t["experiment_id"] for t in out] == ["e0", "e1"]
    assert [(k, str(e)) for k, e in failures] == [
        ("experiments:*", "search_experiments failed on page 1")]
    assert capsys.readouterr().out == (
        "WARNING: discovery skipped experiments:*: RuntimeError: search_experiments failed "
        "on page 1\n")

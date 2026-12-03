import re

import pytest

from osfi_mrm import refresh, scope_ops
from osfi_mrm.config import Scope, Settings
from osfi_mrm.refresh import effective_scopes, stale_keys
from osfi_mrm.scope_ops import keys_to_purge

S = Settings("c", "reg", "smp", (Scope("c", "smp"),), "llm")


def _row(key, catalog="c", schema="smp"):
    return {"model_key": key, "catalog": catalog, "schema": schema}


def test_effective_scopes_bundle_first_then_table_dedup():
    assert effective_scopes(S, ["c.other", "c.smp", "d"]) == [
        Scope("c", "smp"), Scope("c", "other"), Scope("d"),
    ]
    assert effective_scopes(S, []) == [Scope("c", "smp")]


def test_stale_keys_only_within_scopes():
    rows = [_row("c.smp.kept"), _row("c.smp.gone"), _row("c.outside.m", schema="outside"),
            _row("d.x.m", catalog="d", schema="x")]
    assert stale_keys(rows, [Scope("c", "smp")], {"c.smp.kept"}) == ["c.smp.gone"]
    assert stale_keys(rows, [Scope("c")], {"c.smp.kept"}) == ["c.outside.m", "c.smp.gone"]
    assert stale_keys([], [Scope("c")], set()) == []


def test_keys_to_purge_respects_remaining_scopes():
    rows = [_row("c.a.m1", schema="a"), _row("c.b.m2", schema="b")]
    assert keys_to_purge(rows, Scope("c"), remaining=[Scope("c", "b")]) == ["c.a.m1"]
    assert keys_to_purge(rows, Scope("c", "a"), remaining=[]) == ["c.a.m1"]
    assert keys_to_purge(rows, Scope("c", "a"), remaining=[Scope("c")]) == []


class _Row(dict):
    def asDict(self):
        return dict(self)

    def __getitem__(self, k):
        return dict.__getitem__(self, k)


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def collect(self):
        return [_Row(r) for r in self.rows]


class _Spark:
    """Records every sql() call, in order, with its bound args."""

    def __init__(self, inventory=(), runtime_scopes=()):
        self.inventory = [dict(r) for r in inventory]
        self.runtime_scopes = list(runtime_scopes)
        self.calls = []

    def sql(self, stmt, args=None):
        self.calls.append((" ".join(stmt.split()), args))
        if stmt.startswith("DELETE FROM c.reg.model_inventory WHERE model_key = :model_key"):
            self.inventory = [r for r in self.inventory if r["model_key"] != args["model_key"]]
        if stmt.startswith("UPDATE c.reg.harvest_scopes SET active = false"):
            self.runtime_scopes = [s for s in self.runtime_scopes if s != args["s"]]
        if stmt.startswith("SELECT count(*)") and "c.reg.harvest_scopes" in stmt:
            return _Result([{"n": int(args["s"] in getattr(self, "known", set()))}])
        if "FROM c.reg.harvest_scopes" in stmt:
            return _Result([{"scope": s} for s in self.runtime_scopes])
        if "FROM c.reg.model_inventory" in stmt:
            return _Result(self.inventory)
        return _Result([])


def _inv(key, catalog="c", schema="smp", experiment_id=None, registered=True):
    return {"model_key": key, "catalog": catalog, "schema": schema,
            "experiment_id": experiment_id,
            "registered_model_name": key if registered else None}


def _rec(key):
    return {"inventory": {"model_key": key}, "edges": [], "snapshots": []}


@pytest.fixture
def refresh_env(monkeypatch):
    """Patch discover/harvest/write; return a dict the test fills and an event log."""
    env = {"targets": [], "discover_failures": [], "records": [], "harvest_failures": [],
           "events": []}

    def discover(client, w, scopes, failures):
        failures.extend(env["discover_failures"])
        return env["targets"]

    def harvest_targets(client, w, targets, harvested_at, spark=None, failures=None):
        failures.extend(env["harvest_failures"])
        return env["records"]

    def write_records(spark, catalog, registry_schema, records):
        env["events"].append(("write", [r["inventory"]["model_key"] for r in records]))
        spark.calls.append(("<write_records>", None))

    monkeypatch.setattr(refresh, "discover", discover)
    monkeypatch.setattr(refresh, "harvest_targets", harvest_targets)
    monkeypatch.setattr(refresh, "write_records", write_records)
    return env


def _target(key, schema="smp"):
    return {"catalog": "c", "schema": schema, "model_key": key}


PURGED_TABLES = ("model_inventory", "lineage_edges", "monitoring_snapshots", "gap_findings")


def _purges(*keys):
    """The exact (stmt, args) list model_purge_statements issues for *keys*, in order."""
    return [(f"DELETE FROM c.reg.{t} WHERE model_key = :model_key", {"model_key": k})
            for k in keys for t in PURGED_TABLES]


def _deletes(spark):
    return [(stmt, args) for stmt, args in spark.calls if stmt.startswith("DELETE")]


def test_run_refresh_prunes_after_write_with_bound_keys(refresh_env):
    refresh_env["targets"] = [_target("c.smp.kept")]
    refresh_env["records"] = [_rec("c.smp.kept")]
    spark = _Spark(inventory=[_inv("c.smp.kept"), _inv("c.smp.gone")])
    out = refresh.run_refresh(spark, None, None, S, "2026-01-01T00:00:00+00:00")
    assert out == {"scopes": ["c.smp"], "models": 1, "pruned": 1, "failed": [],
                   "not_inventoried": 0}
    kinds = [stmt.split()[0] if stmt != "<write_records>" else stmt for stmt, _ in spark.calls]
    # The model is archived into retired_models (E-23 3.6) before it is purged.
    assert kinds == ["SELECT", "<write_records>", "SELECT", "INSERT", "DELETE", "DELETE",
                     "DELETE", "DELETE"]
    archive = [(stmt, args) for stmt, args in spark.calls if stmt.startswith("INSERT")]
    assert archive[0][0].startswith("INSERT INTO c.reg.retired_models")
    assert archive[0][1] == {"model_key": "c.smp.gone", "reason": "left_scope"}
    assert _deletes(spark) == [
        (f"DELETE FROM c.reg.{t} WHERE model_key = :model_key", {"model_key": "c.smp.gone"})
        for t in ("model_inventory", "lineage_edges", "monitoring_snapshots", "gap_findings")]


def test_run_refresh_does_not_prune_failed_models(refresh_env, capsys):
    refresh_env["targets"] = [_target("c.smp.ok"), _target("c.smp.h")]
    refresh_env["records"] = [_rec("c.smp.ok")]
    refresh_env["discover_failures"] = [("c.smp.d", RuntimeError("x")),
                                        ("experiment:e7", RuntimeError("y")),
                                        ("schema:c.other", RuntimeError("z"))]
    refresh_env["harvest_failures"] = [("c.smp.h", RuntimeError("w"))]
    spark = _Spark(inventory=[
        _inv("c.smp.ok"), _inv("c.smp.d"), _inv("c.smp.h"), _inv("c.smp.gone"),
        _inv("c.smp.exp:a", experiment_id="e7", registered=False),
        _inv("c.smp.reg_on_e7", experiment_id="e7"),
        _inv("c.other.m", schema="other")])
    settings = Settings("c", "reg", "smp", (Scope("c"),), "llm")
    out = refresh.run_refresh(spark, None, None, settings, "x")
    assert out["failed"] == ["c.smp.d", "c.smp.h", "experiment:e7", "schema:c.other"]
    assert out["pruned"] == 2
    assert _deletes(spark) == _purges("c.smp.gone", "c.smp.reg_on_e7")


def test_run_refresh_skips_pruning_a_scope_with_no_discovered_targets(refresh_env, capsys):
    refresh_env["targets"] = [_target("c.smp.kept")]
    refresh_env["records"] = [_rec("c.smp.kept")]
    spark = _Spark(runtime_scopes=["d.x"],
                   inventory=[_inv("c.smp.kept"), _inv("c.smp.gone"),
                              _inv("d.x.m1", catalog="d", schema="x")])
    out = refresh.run_refresh(spark, None, None, S, "x")
    assert out["pruned"] == 1
    assert _deletes(spark) == _purges("c.smp.gone")
    assert capsys.readouterr().out.splitlines() == [
        ("WARNING: not pruning scope d.x: it has 1 registry row(s) but discovery found "
         "no models in it this run (check permissions or the scope name)")]


def test_run_refresh_prunes_nothing_when_every_scope_is_empty(refresh_env):
    spark = _Spark(inventory=[_inv("c.smp.a")])
    out = refresh.run_refresh(spark, None, None, S, "x")
    assert (out["models"], out["pruned"]) == (0, 0)
    assert _deletes(spark) == []


def test_add_scope_binds_values_and_validates():
    spark = _Spark()
    scope_ops.add_scope(spark, S, " c.new ", added_by="o'brien")
    [(stmt, args)] = spark.calls
    assert stmt.startswith("MERGE INTO c.reg.harvest_scopes t USING (SELECT :scope AS scope, "
                           ":added_by AS added_by) s ON t.scope = s.scope")
    assert args == {"scope": "c.new", "added_by": "o'brien"}
    with pytest.raises(ValueError, match=re.escape('invalid scope schema: "x\';drop"')):
        scope_ops.add_scope(spark, S, "c.x';drop", added_by=None)
    assert len(spark.calls) == 1


def test_remove_scope_binds_values_and_purges_uncovered_models(capsys):
    spark = _Spark(runtime_scopes=["d.x"],
                   inventory=[_inv("d.x.m", catalog="d", schema="x"), _inv("c.smp.k")])
    spark.known = {"d.x"}
    assert scope_ops.remove_scope(spark, S, "d.x") == ["d.x.m"]
    assert spark.calls[:2] == [
        ("SELECT count(*) AS n FROM c.reg.harvest_scopes WHERE scope = :s AND active",
         {"s": "d.x"}),
        ("UPDATE c.reg.harvest_scopes SET active = false WHERE scope = :s", {"s": "d.x"})]
    assert _deletes(spark) == [
        (f"DELETE FROM c.reg.{t} WHERE model_key = :model_key", {"model_key": "d.x.m"})
        for t in ("model_inventory", "lineage_edges", "monitoring_snapshots", "gap_findings")]
    assert capsys.readouterr().out == ""


def test_remove_unknown_scope_warns(capsys):
    spark = _Spark(inventory=[_inv("c.smp.k")])
    spark.known = set()
    assert scope_ops.remove_scope(spark, S, "e.y") == []
    assert capsys.readouterr().out == (
        "WARNING: e.y is not an active runtime scope (see the harvest_scopes table); "
        "nothing to deactivate\n")


def test_remove_bundle_scope_is_refused():
    spark = _Spark()
    with pytest.raises(ValueError, match="c.smp comes from the discovery_scopes bundle variable"):
        scope_ops.remove_scope(spark, S, "c.smp")
    assert spark.calls == []


def test_experiment_key_is_stable_across_refreshes_when_a_namesake_disappears(monkeypatch):
    """A and B share the leaf 'claims'. B disappears; A keeps its key and is not pruned."""
    from .fakes import FakeClient, FakeW, experiment, run

    def harvest_targets(client, w, targets, harvested_at, spark=None, failures=None):
        return [{"inventory": {"model_key": t["model_key"], "catalog": t["catalog"],
                               "schema": t["schema"], "experiment_id": t["experiment_id"],
                               "registered_model_name": None},
                 "edges": [], "snapshots": []} for t in targets]

    def write_records(spark, catalog, registry_schema, records):
        keys = {r["inventory"]["model_key"] for r in records}
        spark.inventory = [r for r in spark.inventory if r["model_key"] not in keys]
        spark.inventory += [r["inventory"] for r in records]

    monkeypatch.setattr(refresh, "harvest_targets", harvest_targets)
    monkeypatch.setattr(refresh, "write_records", write_records)
    opted_in = {"mrm_in_scope": "true"}
    a = experiment("11", "/Shared/pricing/claims", opted_in)
    b = experiment("22", "/Shared/reserving/claims", opted_in)
    runs = {"r1": run("r1", "11", tables=["c.smp.t"]), "r2": run("r2", "22", tables=["c.smp.t"])}
    w, spark = FakeW(), _Spark()

    first = refresh.run_refresh(spark, FakeClient(experiments=[a, b], runs=runs), w, S, "t1")
    assert (first["models"], first["pruned"]) == (2, 0)
    assert [r["model_key"] for r in spark.inventory] == ["c.smp.exp:claims@11", "c.smp.exp:claims@22"]

    spark.calls.clear()
    second = refresh.run_refresh(spark, FakeClient(experiments=[a], runs={"r1": runs["r1"]}),
                                 w, S, "t2")
    assert (second["models"], second["pruned"]) == (1, 1)
    assert _deletes(spark) == [
        (f"DELETE FROM c.reg.{t} WHERE model_key = :model_key",
         {"model_key": "c.smp.exp:claims@22"})
        for t in ("model_inventory", "lineage_edges", "monitoring_snapshots", "gap_findings")]
    assert [r["model_key"] for r in spark.inventory] == ["c.smp.exp:claims@11"]


def test_failed_experiment_search_protects_every_experiment_only_row(refresh_env):
    refresh_env["targets"] = [_target("c.smp.kept")]
    refresh_env["records"] = [_rec("c.smp.kept")]
    refresh_env["discover_failures"] = [("experiments:*", RuntimeError("search down"))]
    spark = _Spark(inventory=[_inv("c.smp.kept"), _inv("c.smp.gone"),
                              _inv("c.smp.exp:a@e1", experiment_id="e1", registered=False)])
    out = refresh.run_refresh(spark, None, None, S, "x")
    assert (out["pruned"], out["failed"]) == (1, ["experiments:*"])
    assert _deletes(spark) == [
        (f"DELETE FROM c.reg.{t} WHERE model_key = :model_key", {"model_key": "c.smp.gone"})
        for t in ("model_inventory", "lineage_edges", "monitoring_snapshots", "gap_findings")]


def test_remove_model_archives_then_purges():
    from osfi_mrm.scope_ops import remove_model

    spark = _Spark(inventory=[_inv("c.smp.gone")])
    remove_model(spark, S, "c.smp.gone", reason="left_scope")
    kinds = [stmt.split()[0] for stmt, _ in spark.calls]
    assert kinds == ["INSERT", "DELETE", "DELETE", "DELETE", "DELETE"]


def test_remove_model_without_archive_table_still_purges(capsys):
    from osfi_mrm.scope_ops import remove_model

    class _NoArchive(_Spark):
        def sql(self, stmt, args=None):
            if stmt.startswith("INSERT INTO c.reg.retired_models"):
                raise RuntimeError("[TABLE_OR_VIEW_NOT_FOUND] c.reg.retired_models")
            return super().sql(stmt, args)

    spark = _NoArchive(inventory=[_inv("c.smp.gone")])
    remove_model(spark, S, "c.smp.gone")
    assert len(_deletes(spark)) == 4
    assert "not archived" in capsys.readouterr().out


def test_remove_model_other_archive_errors_stop_the_purge():
    from osfi_mrm.scope_ops import remove_model

    class _Broken(_Spark):
        def sql(self, stmt, args=None):
            if stmt.startswith("INSERT"):
                raise RuntimeError("PERMISSION_DENIED")
            return super().sql(stmt, args)

    spark = _Broken(inventory=[_inv("c.smp.gone")])
    with pytest.raises(RuntimeError):
        remove_model(spark, S, "c.smp.gone")
    assert _deletes(spark) == []


def test_coverage_rows_lists_models_missing_from_the_inventory():
    from types import SimpleNamespace as N

    from osfi_mrm.config import Scope
    from osfi_mrm.refresh import coverage_rows

    models = [N(full_name="c.smp.kept", catalog_name="c", schema_name="smp", owner="o"),
              N(full_name="c.smp.excluded", catalog_name="c", schema_name="smp", owner="o"),
              N(full_name="other.x.shadow", catalog_name="other", schema_name="x", owner="p")]
    rows = coverage_rows(models, {"c.smp.kept"}, [Scope("c", "smp")], "2026-12-02T00:00:00+00:00")
    assert [(r["model_name"], r["reason"]) for r in rows] == [
        ("c.smp.excluded", "in_scope_not_inventoried"), ("other.x.shadow", "outside_scope")]

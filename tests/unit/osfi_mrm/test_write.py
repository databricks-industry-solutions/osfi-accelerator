import sys
import types

import pytest

from osfi_mrm.harvest import write

KEY = "c.s.exp:o'brien"  # a key with a quote must be bound, never interpolated


class _DF:
    def __init__(self, spark, rows):
        self.spark, self.rows = spark, rows
        self.write = self

    def createOrReplaceTempView(self, name):
        self.spark.calls.append((f"<view {name}>", None))

    def mode(self, _):
        return self

    def saveAsTable(self, name):
        self.spark.calls.append((f"<append {name}>", None))


class _Spark:
    def __init__(self):
        self.calls = []

    def sql(self, stmt, args=None):
        self.calls.append((" ".join(stmt.split()), args))

    def createDataFrame(self, rows, schema=None):
        return _DF(self, rows)


@pytest.fixture
def fake_pyspark_types(monkeypatch):
    """write.py imports pyspark lazily; the unit-test env has no pyspark."""
    mod = types.ModuleType("pyspark.sql.types")
    for name in ("ArrayType", "DoubleType", "StringType", "StructField", "StructType",
                 "TimestampType", "IntegerType", "LongType"):
        setattr(mod, name, lambda *a, **k: None)
    monkeypatch.setitem(sys.modules, "pyspark", types.ModuleType("pyspark"))
    monkeypatch.setitem(sys.modules, "pyspark.sql", types.ModuleType("pyspark.sql"))
    monkeypatch.setitem(sys.modules, "pyspark.sql.types", mod)


def _record(key):
    inv = {c: None for c in write._INV_SCALAR_COLS}
    inv.update(model_key=key, details={})
    return {"inventory": inv, "edges": [], "snapshots": []}


def test_write_records_binds_each_model_key_in_its_delete(fake_pyspark_types):
    spark = _Spark()
    write.write_records(spark, "c", "reg", [_record(KEY), _record("c.s.m")])
    deletes = [(s, a) for s, a in spark.calls if s.startswith("DELETE")]
    assert deletes == [
        (f"DELETE FROM c.reg.{t} WHERE array_contains(:model_keys, model_key)",
         {"model_keys": [KEY, "c.s.m"]})
        for t in ("model_inventory", "lineage_edges", "monitoring_snapshots")
    ]
    assert [s.split()[0] for s, _ in spark.calls[3:]] == ["<view", "INSERT"]


def test_write_gap_findings_binds_each_delete_key():
    spark = _Spark()
    write.write_gap_findings(spark, "c", "reg", [], "2026-01-01T00:00:00+00:00",
                             delete_keys=[KEY, "c.s.m"])
    assert spark.calls == [
        ("DELETE FROM c.reg.gap_findings WHERE array_contains(:model_keys, model_key)",
         {"model_keys": [KEY, "c.s.m"]}),
    ]


def test_write_gap_findings_without_keys_or_findings_does_nothing():
    spark = _Spark()
    write.write_gap_findings(spark, "c", "reg", [], "2026-01-01T00:00:00+00:00")
    assert spark.calls == []



def test_write_records_replaces_documentation_rows(fake_pyspark_types):
    spark = _Spark()
    spark.catalog = type("C", (), {"tableExists": staticmethod(lambda t: True)})()
    rec = {**_record(KEY), "documentation": {"model_key": KEY, "notebook": [{"type": "markdown",
                                                                            "source": "x"}],
                                             "harvested_at": "2026-01-01T00:00:00+00:00"}}
    write.write_records(spark, "c", "reg", [rec])
    deletes = [s for s, _ in spark.calls if s.startswith("DELETE")]
    assert "DELETE FROM c.reg.model_documentation WHERE array_contains(:model_keys, model_key)" \
        in deletes


def test_documentation_is_skipped_when_the_table_is_missing(fake_pyspark_types, capsys):
    spark = _Spark()
    spark.catalog = type("C", (), {"tableExists": staticmethod(lambda t: False)})()
    write.write_records(spark, "c", "reg", [{**_record(KEY), "documentation": {"model_key": KEY}}])
    assert "re-run setup" in capsys.readouterr().out


def test_candidate_refresh_merges_only_unreviewed_rows_and_cleans_up(fake_pyspark_types):
    spark = _Spark()
    dropped = []
    frames = []
    spark.catalog = types.SimpleNamespace(dropTempView=dropped.append)

    def dataframe(rows, schema):
        frames.append(rows)
        return _DF(spark, rows)

    spark.createDataFrame = dataframe
    draft = {"candidate_id": "cand-one", "status": "proposed"}
    write.write_rule_candidates(spark, "c", "reg", [draft, draft])
    assert frames == [[draft]]  # duplicate source keys must not invalidate a MERGE
    assert len(dropped) == 1
    statements = [stmt for stmt, _ in spark.calls if not stmt.startswith("<view")]
    assert len(statements) == 1
    assert statements[0].startswith("MERGE INTO c.reg.rule_candidates")
    assert "WHEN MATCHED AND target.status = 'proposed' THEN UPDATE" in statements[0]
    assert "WHEN NOT MATCHED THEN INSERT" in statements[0]
    assert dropped[0] in statements[0]


def test_candidate_merge_failure_still_removes_temporary_view(fake_pyspark_types):
    spark = _Spark()
    dropped = []
    spark.catalog = types.SimpleNamespace(dropTempView=dropped.append)

    def fail(statement):
        raise RuntimeError("concurrent change; retry required")

    spark.sql = fail
    with pytest.raises(RuntimeError, match="retry"):
        write.write_rule_candidates(spark, "c", "reg", [
            {"candidate_id": "cand-one", "status": "proposed"},
        ])
    assert len(dropped) == 1


def test_proposal_writer_rejects_reviewed_records(fake_pyspark_types):
    with pytest.raises(ValueError, match="unreviewed drafts"):
        write.write_rule_candidates(_Spark(), "c", "reg", [
            {"candidate_id": "cand-one", "status": "accepted"},
        ])

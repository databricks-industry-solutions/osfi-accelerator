from types import SimpleNamespace as NS

import pytest

from osfi_mrm.config import Scope, Settings
from osfi_mrm.registry.comments import comment_statements
from osfi_mrm.registry.functions import assistant_function_ddl
from osfi_mrm.registry.setup import setup_statements

S = Settings("cat", "reg", "smp", (Scope("cat", "smp"),), "llm")


def test_setup_order_without_principal():
    stmts = setup_statements(S, app_principal=None)
    # The ownership marker is set atomically with schema creation (no separate ALTER).
    assert stmts[0] == ("CREATE SCHEMA IF NOT EXISTS cat.reg "
                        "WITH DBPROPERTIES ('osfi_mrm.managed' = 'true')")
    assert stmts[1] == ("CREATE SCHEMA IF NOT EXISTS cat.smp "
                        "WITH DBPROPERTIES ('osfi_mrm.managed' = 'true')")
    tables = ("model_inventory", "lineage_edges", "monitoring_snapshots", "gap_findings",
              "harvest_scopes", "model_documentation", "rule_catalog", "rule_candidates", "signoff_decisions",
              "signoff_conditions", "signoff_submissions", "prevalidation_runs", "prevalidation_findings", "findings_history", "scorecard_history", "appetite_status", "appetite_scope", "appetite_history", "model_consumers", "retired_models", "evaluation_runs",
          "signoff_conditions_met")
    n = 2 + len(tables)
    assert [s.split("(")[0].strip() for s in stmts[2:n]] == [
        f"CREATE TABLE IF NOT EXISTS cat.reg.{t}" for t in tables]
    # The empty evidence_packs placeholder follows the registry tables (default source).
    assert stmts[n].startswith("CREATE TABLE IF NOT EXISTS cat.reg.evidence_packs (")
    n += 1
    framework = ("controls", "framework_requirements", "control_attestations",
                 "control_status_history")
    assert stmts[n] == "CREATE VOLUME IF NOT EXISTS cat.reg.frameworks"
    assert [s.split("(")[0].strip() for s in stmts[n + 1:n + 5]] == [
        f"CREATE TABLE IF NOT EXISTS cat.reg.{t}" for t in framework]
    n += 5
    assert stmts[n].splitlines()[0] == "CREATE OR REPLACE VIEW cat.reg.mrm_scorecard AS"
    assert stmts[n + 1].splitlines()[0] == "CREATE OR REPLACE VIEW cat.reg.signoff_status AS"
    assert stmts[n + 2].splitlines()[0] == "CREATE OR REPLACE VIEW cat.reg.model_facts AS"
    assert stmts[n + 3].splitlines()[:3] == [
        "CREATE OR REPLACE VIEW cat.reg.mrm_metrics", "WITH METRICS", "LANGUAGE YAML"]
    assert stmts[n + 4].splitlines()[0] == (
        "CREATE OR REPLACE VIEW cat.reg.prevalidation_latest AS")
    assert stmts[n + 5].splitlines()[0] == "CREATE OR REPLACE VIEW cat.reg.control_status AS"
    assert stmts[n + 6].splitlines()[0] == "CREATE OR REPLACE VIEW cat.reg.framework_status AS"
    n += 2
    assert stmts[n + 5].startswith("CREATE OR REPLACE FUNCTION cat.reg.get_model_gaps(")
    assert stmts[n + 6].startswith("CREATE OR REPLACE FUNCTION cat.reg.list_models_by_gap(")
    assert stmts[n + 7].startswith("CREATE OR REPLACE FUNCTION cat.reg.is_approved(")
    assert stmts[n + 8].startswith("CREATE OR REPLACE FUNCTION cat.reg.get_signoff(")
    assert stmts[n + 9].startswith("CREATE OR REPLACE FUNCTION cat.reg.list_models_due_for_review(")
    assert stmts[n + 10].startswith("CREATE OR REPLACE FUNCTION cat.reg.appetite_summary(")
    assert stmts[n + 11].startswith("CREATE OR REPLACE FUNCTION cat.reg.board_summary(")
    assert stmts[n + 12].startswith("CREATE OR REPLACE FUNCTION cat.reg.material_changes(")
    assert stmts[n + 13].startswith("CREATE OR REPLACE FUNCTION cat.reg.security_evidence(")
    assert stmts[n + 14:-7] == comment_statements("cat", "reg")
    assert stmts[-7].startswith("INSERT INTO cat.reg.signoff_conditions_met ")  # legacy backfill
    # Retention and decision history: re-asserted append-only on every run (upgrades too).
    assert stmts[-6:] == [f"ALTER TABLE cat.reg.{t} SET TBLPROPERTIES ('delta.appendOnly' = 'true')"
                          for t in ("evaluation_runs", "signoff_decisions", "signoff_conditions",
                                    "signoff_conditions_met", "signoff_submissions",
                                    "control_attestations")]
    assert [s.split()[0] for s in stmts].count("GRANT") == 0


def test_setup_grants_app_principal_last():
    """Rule 6 (one point of modification): the app's service principal is the only writer of
    the tables its endpoints write; it reads the rest of the registry."""
    sp = "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"
    stmts = setup_statements(S, app_principal=sp)
    assert stmts[-8:] == [
        f"GRANT USE CATALOG ON CATALOG cat TO `{sp}`",
        f"GRANT USE SCHEMA ON SCHEMA cat.reg TO `{sp}`",
        f"GRANT SELECT ON SCHEMA cat.reg TO `{sp}`",
        f"GRANT SELECT, MODIFY ON TABLE cat.reg.signoff_decisions TO `{sp}`",
        f"GRANT SELECT, MODIFY ON TABLE cat.reg.signoff_conditions TO `{sp}`",
        f"GRANT SELECT, MODIFY ON TABLE cat.reg.signoff_conditions_met TO `{sp}`",
        f"GRANT SELECT, MODIFY ON TABLE cat.reg.signoff_submissions TO `{sp}`",
        f"GRANT SELECT, MODIFY ON TABLE cat.reg.control_attestations TO `{sp}`",
    ]
    grants = [s for s in stmts if s.startswith("GRANT")]
    writable = ("signoff_decisions", "signoff_conditions", "signoff_conditions_met",
                "signoff_submissions",
                "control_attestations")
    assert all("MODIFY" not in g or any(t in g for t in writable) for g in grants)
    assert not any("evidence_packs" in g for g in grants)


EXT = "pub.signoff.evidence_packs"
S_EXT = Settings("cat", "reg", "smp", (Scope("cat", "smp"),), "llm", evidence_packs_source=EXT)


def test_setup_never_creates_comments_or_writes_an_external_evidence_packs():
    sp = "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"
    for stmts in (setup_statements(S_EXT, None), setup_statements(S_EXT, sp)):
        users = [s for s in stmts if EXT in s]
        # The only statement naming it is the view that reads it.
        assert [u.splitlines()[0] for u in users] == [
            "CREATE OR REPLACE VIEW cat.reg.signoff_status AS"]
        assert not any("cat.reg.evidence_packs" in s for s in stmts)
        for s in stmts:
            if "evidence_packs" in s:
                head = s.split("AS", 1)[0].upper()
                assert not head.startswith(("INSERT", "MERGE", "COMMENT", "ALTER", "DROP",
                                            "UPDATE", "DELETE", "GRANT", "CREATE TABLE"))


def test_setup_with_an_existing_evidence_packs_leaves_it_alone():
    """An accelerator-created table from an older setup, or a publisher's object of the same
    name: no CREATE, no COMMENT, no ALTER; its rows stay (setup never writes them)."""
    stmts = setup_statements(S, None, create_evidence_packs=False)
    assert not any("cat.reg.evidence_packs" in s and not s.startswith("CREATE OR REPLACE VIEW")
                   for s in stmts)
    assert all("evidence_packs" not in s for s in comment_statements("cat", "reg"))


def test_settings_evidence_packs_default_and_external():
    assert S.evidence_packs == "cat.reg.evidence_packs" and S.evidence_packs_in_registry
    assert S_EXT.evidence_packs == EXT and not S_EXT.evidence_packs_in_registry


def test_setup_rejects_non_uuid_principal():
    with pytest.raises(ValueError):
        setup_statements(S, app_principal="x`; DROP")


def test_comments_cover_every_registry_object():
    joined = "\n".join(comment_statements("cat", "reg"))
    assert joined.startswith("COMMENT ON SCHEMA cat.reg IS")
    for obj in ["model_inventory", "gap_findings", "mrm_scorecard", "harvest_scopes"]:
        assert f"COMMENT ON TABLE cat.reg.{obj} IS" in joined
    assert "harvest_targets" not in joined


def test_assistant_functions_reference_registry():
    ddl = assistant_function_ddl("cat", "reg")
    assert len(ddl) == 9
    assert all("FROM cat.reg.gap_findings" in d for d in ddl[:2])
    assert all("FROM cat.reg.signoff_status" in d for d in ddl[2:5])
    assert "FROM cat.reg.appetite_status" in ddl[5]
    assert all("{" not in d for d in ddl)


class _CountingW:
    def __init__(self, props):
        from types import SimpleNamespace as NS

        from databricks.sdk.errors import NotFound

        self.gets = []

        def get(full_name):
            self.gets.append(full_name)
            if props.get(full_name) is None:
                raise NotFound(full_name)
            return NS(properties=props[full_name])

        self.schemas = NS(get=get)


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def collect(self):
        return self.rows


class _Spark:
    """Records statements. DESCRIBE answers with an up-to-date table (no migration needed)."""

    def __init__(self, columns=("decision_id", "residual_risk", "justification",
                                "data_fingerprint", "evidence_hash", "evidence_format",
                                "submitted_by", "identity_source", "source_system",
                                "controls", "reviewed_by", "reviewed_at", "met_op_id")):
        self.statements = []
        self.columns = columns
        self.existing: set[str] = set()
        self.catalog = NS(tableExists=lambda name: name in self.existing)

    def sql(self, stmt):
        if stmt.startswith("DESCRIBE TABLE"):
            return _Rows([{"col_name": c} for c in self.columns])
        self.statements.append(stmt)


_MARKED = {"cat.reg": {"osfi_mrm.managed": "true"}, "cat.smp": None}


def test_run_setup_creates_the_placeholder_only_when_absent():
    from osfi_mrm.registry.setup import run_setup

    spark = _Spark()
    run_setup(spark, _CountingW(_MARKED), S, None)
    assert sum(s.startswith("CREATE TABLE IF NOT EXISTS cat.reg.evidence_packs") for s in
               spark.statements) == 1
    rerun = _Spark()
    rerun.existing = {"cat.reg.evidence_packs"}  # created by an earlier run, or replaced
    run_setup(rerun, _CountingW(_MARKED), S, None)
    assert rerun.statements == setup_statements(S, None, create_evidence_packs=False)
    assert not any("cat.reg.evidence_packs" in s and "signoff_status" not in s
                   for s in rerun.statements)


def test_run_setup_reads_an_existing_external_source_and_refuses_a_missing_one():
    from osfi_mrm.registry.setup import run_setup

    spark = _Spark()
    spark.existing = {EXT}
    run_setup(spark, _CountingW(_MARKED), S_EXT, None)
    assert spark.statements == setup_statements(S_EXT, None)
    missing = _Spark()
    with pytest.raises(ValueError, match="evidence_packs source pub.signoff.evidence_packs"):
        run_setup(missing, _CountingW(_MARKED), S_EXT, None)
    assert missing.statements == []


def test_run_setup_reads_each_schema_once_for_the_ownership_check():
    from osfi_mrm.registry.setup import run_setup

    w = _CountingW({"cat.reg": {"osfi_mrm.managed": "true"}, "cat.smp": None})
    spark = _Spark()
    assert run_setup(spark, w, S, None) is None
    assert w.gets == ["cat.reg", "cat.smp"]
    assert spark.statements == setup_statements(S, None)


def test_run_setup_refuses_unmarked_schema_after_one_read():
    from osfi_mrm.registry.setup import run_setup

    w = _CountingW({"cat.reg": {"owner": "someone"}, "cat.smp": None})
    spark = _Spark()
    with pytest.raises(ValueError, match=(
            "schema cat.reg already exists and was not created by this accelerator; "
            "choose another schema with --var registry_schema=<name>")):
        run_setup(spark, w, S, None)
    assert w.gets == ["cat.reg"]
    assert spark.statements == []


def test_migrate_columns_adds_only_missing_signoff_columns():
    from osfi_mrm.registry.setup import migrate_columns

    spark = _Spark(columns=("decision_id", "residual_risk", "# Partition Information",
                            "controls", "reviewed_by", "reviewed_at"))
    done = migrate_columns(spark, S)
    assert done == [("ALTER TABLE cat.reg.signoff_decisions ADD COLUMNS "
                     "(justification STRING, data_fingerprint STRING, evidence_hash STRING, "
                     "evidence_format STRING, submitted_by STRING, identity_source STRING, "
                     "source_system STRING)"),
                    ("ALTER TABLE cat.reg.control_attestations ADD COLUMNS "
                     "(identity_source STRING, source_system STRING)"),
                    "ALTER TABLE cat.reg.signoff_conditions ADD COLUMNS (met_op_id STRING)"]
    assert migrate_columns(_Spark(), S) == []


def test_run_setup_migrates_columns_before_creating_views():
    from osfi_mrm.registry.setup import run_setup

    class _Order(_Spark):
        def sql(self, stmt):
            if stmt.startswith("DESCRIBE TABLE"):
                self.statements.append("DESCRIBE")
                return _Rows([{"col_name": "decision_id"}])
            self.statements.append(stmt)

    spark = _Order()
    run_setup(spark, _CountingW({"cat.reg": {"osfi_mrm.managed": "true"}, "cat.smp": None}), S, None)
    first_view = next(i for i, s in enumerate(spark.statements) if s.startswith("CREATE OR REPLACE VIEW"))
    alter = next(i for i, s in enumerate(spark.statements) if s.startswith("ALTER TABLE cat.reg.signoff_decisions ADD COLUMNS"))
    assert alter < first_view


def test_migrate_columns_adds_rule_controls_and_map_review_columns():
    from osfi_mrm.registry.setup import migrate_columns

    done = migrate_columns(_Spark(columns=("decision_id",)), S)
    assert "ALTER TABLE cat.reg.rule_catalog ADD COLUMNS (controls ARRAY<STRING>)" in done
    assert ("ALTER TABLE cat.reg.framework_requirements ADD COLUMNS "
            "(reviewed_by STRING, reviewed_at STRING)") in done


def test_setup_appends_legacy_completions_as_events_once():
    from osfi_mrm.registry.ops import legacy_met_backfill_sql

    stmts = setup_statements(S, app_principal=None)
    backfill = legacy_met_backfill_sql("cat.reg", "uc")
    assert backfill in stmts
    # After the tables exist, before the append-only property is re-asserted.
    assert stmts.index(backfill) > max(i for i, x in enumerate(stmts) if x.startswith("CREATE TABLE"))
    assert backfill.lstrip().startswith("INSERT INTO cat.reg.signoff_conditions_met")
    assert "NOT EXISTS" in backfill and "met_at IS NOT NULL AND c.met_by IS NOT NULL" in backfill
    assert "UPDATE" not in backfill.upper()

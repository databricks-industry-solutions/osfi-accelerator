import json
import re

from osfi_mrm.registry.genie import build_serialized_space
from osfi_mrm.registry.ops import model_purge_statements, scorecard_view_ddl
from osfi_mrm.registry.setup import setup_statements


def test_purge_covers_four_registry_tables_in_order_parameterized():
    stmts = model_purge_statements("c", "r")
    assert stmts == [
        f"DELETE FROM c.r.{t} WHERE model_key = :model_key"
        for t in ["model_inventory", "lineage_edges", "monitoring_snapshots", "gap_findings"]
    ]


def test_scorecard_view_ddl_shape():
    lines = scorecard_view_ddl("c", "mrm_registry").splitlines()
    assert lines == [
        "CREATE OR REPLACE VIEW c.mrm_registry.mrm_scorecard AS",
        "SELECT",
        "    i.model_key,",
        "    i.schema,",
        "    i.use_case,",
        "    i.model_type,",
        "    i.registration_status,",
        "    i.endpoint_name,",
        # E-23 2.3: the risk tier sits beside the evidence
        "    i.details:risk_tier::string AS risk_tier,",
        "    i.details:materiality::string AS materiality,",
        # LEFT JOIN below, so zero-gap models still appear with a coalesced count
        "    coalesce(g.gap_count, 0) AS gap_count,",
        # severity rank from the subquery mapped back to a label
        ("    CASE g.sev_rank WHEN 3 THEN 'high' WHEN 2 THEN 'warn' WHEN 1 THEN 'info' END"
         " AS max_severity,"),
        "    g.dimensions",
        "FROM c.mrm_registry.model_inventory i",
        "LEFT JOIN (",
        "    SELECT",
        "        model_key,",
        "        count(*) AS gap_count,",
        ("        max(CASE severity WHEN 'high' THEN 3 WHEN 'warn' THEN 2 WHEN 'info' THEN 1"
         " ELSE 0 END) AS sev_rank,"),
        "        array_join(collect_set(dimension), ',') AS dimensions",
        "    FROM c.mrm_registry.gap_findings",
        "    GROUP BY model_key",
        ") g ON i.model_key = g.model_key",
    ]


def test_serialized_space_is_valid_v2_object_with_registry_tables():
    obj = build_serialized_space("c", "mrm_registry",
                                 ["model_inventory", "gap_findings", "mrm_scorecard"],
                                 ["Which models have gaps?"])
    assert isinstance(obj, dict)
    assert obj["version"] == 2
    idents = [t["identifier"] for t in obj["data_sources"]["tables"]]
    assert idents == ["c.mrm_registry.gap_findings", "c.mrm_registry.model_inventory",
                      "c.mrm_registry.mrm_scorecard"]
    # sample questions: each {id: 32-hex, question: [text]} (Genie API shape)
    sq = obj["config"]["sample_questions"]
    assert sq[0]["question"] == ["Which models have gaps?"]
    assert re.fullmatch(r"[0-9a-f]{32}", sq[0]["id"])

def test_serialized_space_omits_config_when_no_questions():
    obj = build_serialized_space("c", "mrm_registry", ["model_inventory"], [])
    assert "config" not in obj


def test_serialized_space_tables_sorted_by_identifier():
    obj = build_serialized_space("c", "mrm_registry",
                                 ["mrm_scorecard", "model_inventory", "gap_findings"], [])
    idents = [t["identifier"] for t in obj["data_sources"]["tables"]]
    assert idents == sorted(idents)


SID = "ab" * 16  # built, not literal: a fixed 32-hex fixture stays neutral
PRINCIPAL = "11111111-2222-3333-4444-555555555555"


class _FakeApi:
    def __init__(self, existing=()):
        self.calls = []
        self.existing = set(existing)

    def do(self, method, path, query=None, body=None):
        from databricks.sdk.errors import NotFound

        self.calls.append((method, path, body))
        if method == "GET":
            if path.rsplit("/", 1)[1] not in self.existing:
                raise NotFound("gone")
            return {}
        if method == "POST":
            return {"space_id": SID}
        return {}


class _FakeW:
    def __init__(self, api, schemas=None):
        from types import SimpleNamespace as NS

        from databricks.sdk.errors import NotFound

        self.api_client = api
        props = schemas if schemas is not None else {}

        def get(full_name):
            if full_name not in props:
                raise NotFound("absent")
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
                                "controls", "reviewed_by", "reviewed_at")):
        self.statements = []
        self.columns = columns

    def sql(self, stmt):
        if stmt.startswith("DESCRIBE TABLE"):
            return _Rows([{"col_name": c} for c in self.columns])
        self.statements.append(stmt)


def _settings():
    from osfi_mrm.config import Settings

    return Settings("cat", "reg", "smp", (), "ep")


def test_upsert_space_creates_when_no_recorded_id_and_grants_app_via_patch():
    from osfi_mrm.registry.genie import OPTIONAL_TABLES, SAMPLE_QUESTIONS, TABLES, upsert_space

    api = _FakeApi()
    assert upsert_space(_FakeW(api), _settings(), "wh1", PRINCIPAL) == SID
    assert [c[0] for c in api.calls] == ["POST", "PATCH"]  # no list, no title search
    post = api.calls[0]
    assert post[1] == "/api/2.0/genie/spaces"
    assert post[2]["title"] == "MRM Registry" and post[2]["warehouse_id"] == "wh1"
    # the fake workspace has no tables API, so optional tables are treated as absent
    assert json.loads(post[2]["serialized_space"]) == build_serialized_space(
        "cat", "reg", [t for t in TABLES if t not in OPTIONAL_TABLES], list(SAMPLE_QUESTIONS),
        example_model_key="cat.smp.pd_classifier",
    )
    assert api.calls[1][1] == f"/api/2.0/permissions/genie/{SID}"
    assert api.calls[1][2] == {
        "access_control_list": [
            {"service_principal_name": PRINCIPAL, "permission_level": "CAN_RUN"}
        ]
    }


def test_upsert_space_no_permission_call_without_principal():
    from osfi_mrm.registry.genie import upsert_space

    api = _FakeApi()
    upsert_space(_FakeW(api), _settings(), "wh")
    assert [c[0] for c in api.calls] == ["POST"]


def test_upsert_space_patches_only_the_recorded_existing_id():
    from osfi_mrm.registry.genie import upsert_space

    api = _FakeApi(existing={SID})
    assert upsert_space(_FakeW(api), _settings(), "wh2", None, recorded_id=SID) == SID
    assert [(c[0], c[1]) for c in api.calls] == [
        ("GET", f"/api/2.0/genie/spaces/{SID}"),
        ("PATCH", f"/api/2.0/genie/spaces/{SID}"),
    ]
    assert api.calls[1][2]["warehouse_id"] == "wh2" and "title" not in api.calls[1][2]


def test_upsert_space_recreates_when_recorded_id_is_gone():
    from osfi_mrm.registry.genie import upsert_space

    api = _FakeApi()
    assert upsert_space(_FakeW(api), _settings(), "wh", None, recorded_id="f" * 32) == SID
    assert [c[0] for c in api.calls] == ["GET", "POST"]


def _managed(**extra):
    return {"osfi_mrm.managed": "true", **extra}


def test_run_setup_records_new_space_id_on_registry_schema():
    from osfi_mrm.registry.setup import run_setup

    spark, api = _Spark(), _FakeApi()
    w = _FakeW(api, {"cat.reg": _managed(), "cat.smp": _managed()})
    assert run_setup(spark, w, _settings(), None, "wh") == SID
    assert spark.statements[-1] == (
        f"ALTER SCHEMA cat.reg SET DBPROPERTIES ('osfi_mrm.genie_space_id' = '{SID}')"
    )


def test_run_setup_rerun_with_recorded_space_does_not_rerecord():
    from osfi_mrm.registry.setup import run_setup

    spark, api = _Spark(), _FakeApi(existing={SID})
    w = _FakeW(api, {"cat.reg": _managed(**{"osfi_mrm.genie_space_id": SID}),
                     "cat.smp": _managed()})
    assert run_setup(spark, w, _settings(), None, "wh") == SID
    assert spark.statements == setup_statements(_settings(), None)
    assert [c[0] for c in api.calls] == ["GET", "PATCH"]


def test_run_setup_without_warehouse_touches_no_genie_api():
    from osfi_mrm.registry.setup import run_setup

    api = _FakeApi()
    assert run_setup(_Spark(), _FakeW(api, {}), _settings(), None) is None
    assert api.calls == []


def test_run_setup_refuses_existing_unmarked_schema():
    import pytest

    from osfi_mrm.registry.setup import run_setup

    spark = _Spark()
    w = _FakeW(_FakeApi(), {"cat.reg": {}, "cat.smp": _managed()})
    with pytest.raises(ValueError, match="--var registry_schema"):
        run_setup(spark, w, _settings(), None, "wh")
    assert spark.statements == []
    w = _FakeW(_FakeApi(), {"cat.smp": None})
    with pytest.raises(ValueError, match="--var samples_schema"):
        run_setup(spark, w, _settings(), None)


def test_run_setup_proceeds_when_schemas_absent_or_marked():
    from osfi_mrm.registry.setup import run_setup

    spark = _Spark()
    run_setup(spark, _FakeW(_FakeApi(), {}), _settings(), None)
    assert spark.statements == setup_statements(_settings(), None)
    spark2 = _Spark()
    run_setup(spark2, _FakeW(_FakeApi(), {"cat.reg": _managed(), "cat.smp": _managed()}),
              _settings(), None)
    assert spark2.statements == setup_statements(_settings(), None)


def test_signoff_status_view_uses_latest_approver_decision():
    from osfi_mrm.registry.ops import signoff_status_view_ddl

    ddl = signoff_status_view_ddl("c", "r")
    assert ddl.splitlines()[0] == "CREATE OR REPLACE VIEW c.r.signoff_status AS"
    assert "PARTITION BY model_key, model_version, role ORDER BY decided_at DESC" in ddl
    for state in ("pending", "rejected", "review_due", "conditional", "approved"):
        assert f"'{state}'" in ddl
    assert "FROM c.r.model_inventory i" in ddl


def test_retire_statement_archives_inventory_versions_and_lineage():
    from osfi_mrm.registry.ops import model_retire_statement

    stmt = model_retire_statement("c", "r")
    assert stmt.startswith("INSERT INTO c.r.retired_models\n")
    assert "FROM c.r.model_inventory i" in stmt and "FROM c.r.lineage_edges l" in stmt
    assert "FROM c.r.model_documentation d" in stmt
    assert ":model_key" in stmt and ":reason" in stmt and "{" not in stmt
    assert "DELETE" not in stmt.upper() and "UPDATE" not in stmt.upper()


def test_retired_models_is_never_purged():
    assert all("retired_models" not in s for s in model_purge_statements("c", "r"))


def test_signoff_status_review_triggers_and_rating_status():
    from osfi_mrm.registry.ops import signoff_status_view_ddl

    ddl = signoff_status_view_ddl("c", "r")
    for trigger in ("overdue", "breach", "data_changed", "rating_changed"):
        assert f"'{trigger}'" in ddl
    for status in ("provisional", "confirmed", "changed"):
        assert f"'{status}'" in ddl
    assert "decision <> 'exempt'" in ddl and "{" not in ddl


def test_signoff_status_contract_v01_stale_and_overdue_conditions():
    """Sign-off data contract v0.1: stale when the approval's evidence hash no longer matches the
    version's current pack (both known); overdue unmet conditions counted per approval."""
    from osfi_mrm.registry.ops import signoff_status_view_ddl

    ddl = signoff_status_view_ddl("c", "r")
    assert "LEFT JOIN c.r.evidence_packs p ON p.model_key = i.model_key" in ddl
    assert "a.evidence_hash IS NOT NULL AND p.evidence_hash IS NOT NULL" in ddl
    assert "WHEN stale THEN 'stale'" in ddl
    # stale outranks the review triggers and the approved states, so is_approved() is false.
    assert ddl.index("WHEN stale") < ddl.index("THEN 'review_due'") < ddl.index("'conditional'\n")
    assert "c.r.signoff_conditions c WHERE c.decision_id = a.decision_id" in ddl
    assert "open_conditions_overdue" in ddl.split("FROM base")[0].rsplit("SELECT", 1)[1]

from __future__ import annotations

from types import SimpleNamespace as NS

import pytest
from mrm_app import queries
from mrm_app.settings import Settings, SettingsError
from mrm_app.sql import StatementError, rows_from_response

from tests.unit.app.fakes import (
    OBO,
    SETTINGS,
    TOKEN,
    FakeClient,
    FakeExecutor,
    FakeGenie,
    FakeSchemas,
    make_app,
)
from tests.unit.app.fakes import missing as missing_table

SCORECARD = [
    {"model_key": "cat.s.credit", "schema": "s", "use_case": "credit", "model_type": "classifier",
     "registration_status": "registered", "endpoint_name": "ep", "gap_count": 2,
     "max_severity": "high", "dimensions": "monitoring", "owner": "o", "model_version": "3",
     "champion_version": "3", "harvested_at": None},
    {"model_key": "cat.s.glm", "schema": "s", "use_case": "glm", "model_type": "glm",
     "registration_status": "unregistered", "endpoint_name": None, "gap_count": 0,
     "max_severity": None, "dimensions": None, "owner": None, "model_version": None,
     "champion_version": None, "harvested_at": None},
]


def client(responses=None, fake_client=None, settings=SETTINGS):
    ex = FakeExecutor(responses)
    return make_app(ex, fake_client, settings).test_client(), ex


# --- auth -----------------------------------------------------------------------------------

def test_requires_forwarded_token():
    c, ex = client({"SCORECARD": SCORECARD})
    r = c.get("/api/registry/overview")
    assert r.status_code == 401
    assert ex.calls == []


def test_local_dev_falls_back_to_ambient_client():
    s = Settings("cat", "reg", "wh", local_dev=True)
    ex = FakeExecutor({"SCORECARD": []})
    app = make_app(ex, settings=s)
    r = app.test_client().get("/api/registry/overview")
    assert r.status_code == 200
    assert app.config["SEEN_TOKENS"] == [None]


def test_obo_token_is_used_and_never_echoed():
    ex = FakeExecutor({"SCORECARD": StatementError(f"boom {TOKEN} host.example", "INTERNAL")})
    app = make_app(ex)
    r = app.test_client().get("/api/registry/overview", headers=OBO)
    assert app.config["SEEN_TOKENS"] == [TOKEN]
    assert r.status_code == 502
    assert TOKEN not in r.get_data(as_text=True)
    assert "host.example" not in r.get_data(as_text=True)


def test_whoami_reports_caller_and_mode_without_secrets():
    c, _ = client()
    body = c.get("/api/health/whoami", headers=OBO).get_json()
    assert body == {"caller": "viewer-one", "auth_mode": "obo", "backend": "warehouse",
                    "catalog": "cat", "schema": "reg"}


def test_permission_errors_map_to_403():
    c, _ = client({"SCORECARD": StatementError("[INSUFFICIENT_PERMISSIONS] no", "PERMISSION_DENIED")})
    r = c.get("/api/registry/overview", headers=OBO)
    assert r.status_code == 403


# --- settings -------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["", "a.b", "x;drop", "1abc", "a b", "`x`"])
def test_identifiers_are_validated(bad):
    env = {"DATABRICKS_WAREHOUSE_ID": "wh", "MRM_CATALOG": bad, "MRM_REGISTRY_SCHEMA": "reg"}
    with pytest.raises(SettingsError):
        Settings.from_env(env)


def test_settings_from_env():
    s = Settings.from_env({"DATABRICKS_WAREHOUSE_ID": "wh", "MRM_CATALOG": "main"})
    assert (s.catalog, s.schema, s.warehouse_id, s.local_dev) == ("main", "mrm_registry", "wh", False)
    assert s.llm_endpoint == ""  # AI pre-check off unless MRM_LLM_ENDPOINT is set
    with pytest.raises(SettingsError):
        Settings.from_env({"MRM_CATALOG": "main"})


# --- queries --------------------------------------------------------------------------------

def test_every_call_passes_catalog_and_schema_params():
    c, ex = client({"SCORECARD": SCORECARD, "MODEL_INVENTORY": [SCORECARD[0]]})
    c.get("/api/registry/overview", headers=OBO)
    c.get("/api/registry/models/cat.s.credit", headers=OBO)
    c.get("/api/rules/catalog", headers=OBO)
    c.get("/api/rules/candidates", headers=OBO)
    c.get("/api/signoff/queue", headers=OBO)
    assert ex.calls
    for name, params in ex.calls:
        sql = queries.ALL[name]
        for p in params:
            assert f":{p}" in sql, (name, p)
        if ":catalog" in sql:
            assert params["catalog"] == "cat" and params["schema"] == "reg", name
        else:  # the configured evidence_packs source, default <registry>.evidence_packs
            assert params["evidence_packs"] == "cat.reg.evidence_packs", name


def test_evidence_packs_source_comes_from_settings():
    assert Settings.from_env({"DATABRICKS_WAREHOUSE_ID": "wh", "MRM_CATALOG": "cat"}
                             ).evidence_packs == "cat.mrm_registry.evidence_packs"
    ext = Settings.from_env({"DATABRICKS_WAREHOUSE_ID": "wh", "MRM_CATALOG": "cat",
                             "MRM_EVIDENCE_PACKS": "pub.signoff.evidence_packs"})
    assert ext.evidence_packs == "pub.signoff.evidence_packs"
    for bad in ("pub.evidence_packs", "pub.s.e;drop", "a.b.c.d"):
        with pytest.raises(SettingsError):
            Settings.from_env({"DATABRICKS_WAREHOUSE_ID": "wh", "MRM_CATALOG": "cat",
                               "MRM_EVIDENCE_PACKS": bad})
    c, ex = client({"MODEL_INVENTORY": [SCORECARD[0]]},
                   settings=Settings("cat", "reg", "wh", evidence_packs_source=ext.evidence_packs))
    c.get("/api/registry/models/cat.s.credit", headers=OBO)
    (params,) = [p for n, p in ex.calls if n == "EVIDENCE_PACK"]
    assert params["evidence_packs"] == "pub.signoff.evidence_packs"


def test_model_key_goes_in_a_parameter_not_the_sql():
    key = "cat.s.m'; DROP TABLE x; --"
    c, ex = client({"MODEL_INVENTORY": []})
    r = c.get(f"/api/registry/models/{key}", headers=OBO)
    assert r.status_code == 404
    assert ex.calls == [("MODEL_INVENTORY", {"catalog": "cat", "schema": "reg", "model_key": key})]


# --- endpoints ------------------------------------------------------------------------------

def test_overview_kpis_and_signoff_join():
    status = [{"model_key": "cat.s.credit", "model_version": "3", "signoff_state": "approved",
               "decided_at": "2026-11-01T00:00:00Z"}]
    c, _ = client({"SCORECARD": SCORECARD, "SIGNOFF_STATUS": status})
    body = c.get("/api/registry/overview", headers=OBO).get_json()
    assert body["kpis"] == {"models": 2, "served": 1, "high_gaps": 1, "pending_signoff": 1,
                            "retired": 0, "not_inventoried": 0, "decommissioned": 0}
    states = {m["model_key"]: m["signoff_state"] for m in body["models"]}
    assert states == {"cat.s.credit": "approved", "cat.s.glm": "pending"}
    assert body["signoff_available"] is True


def test_overview_tolerates_missing_signoff_view():
    c, _ = client({"SCORECARD": SCORECARD, "SIGNOFF_STATUS": missing_table()})
    body = c.get("/api/registry/overview", headers=OBO).get_json()
    assert body["signoff_available"] is False
    assert body["kpis"]["pending_signoff"] is None
    assert all(m["signoff_state"] is None for m in body["models"])


def test_missing_core_table_is_404_with_guidance():
    c, _ = client({"SCORECARD": missing_table()})
    r = c.get("/api/registry/overview", headers=OBO)
    assert r.status_code == 404
    assert "setup" in r.get_json()["message"]


def test_model_document_shape():
    c, _ = client({
        "MODEL_INVENTORY": [{"model_key": "cat.s.credit", "details": '{"risk_tier":"high"}'}],
        "MODEL_LINEAGE": [{"edge_type": "data", "target": "t"}],
        "MODEL_MONITORING": [{"source": "monitor_profile"}],
        "MODEL_FINDINGS": [{"severity": "warn", "rule_id": "e23.x", "requirement": "3.6"}],
        "MODEL_SIGNOFFS": [{"decision": "condition", "role": "approver"}],
        "MODEL_SIGNOFF_STATUS": [{"signoff_state": "conditional"}],
    })
    body = c.get("/api/registry/models/cat.s.credit", headers=OBO).get_json()
    assert set(body) == {"inventory", "lineage", "monitoring", "findings", "signoffs",
                         "signoff_status", "signoff_available", "prevalidation",
                         "documentation", "documentation_available", "guidance", "tier_policy",
                         "consumers", "conditions", "evidence_pack", "submission", "evaluations"}
    assert body["findings"][0]["requirement"] == "3.6"
    assert body["signoffs"][0]["decision"] == "condition"


def test_model_document_without_signoff_tables():
    c, _ = client({"MODEL_INVENTORY": [{"model_key": "k"}], "MODEL_SIGNOFFS": missing_table(),
                   "MODEL_SIGNOFF_STATUS": missing_table()})
    body = c.get("/api/registry/models/k", headers=OBO).get_json()
    assert body["signoff_available"] is False and body["signoffs"] == []


def test_model_document_includes_latest_prevalidation():
    c, x = client({
        "MODEL_INVENTORY": [{"model_key": "k"}],
        "MODEL_PREVALIDATION_RUNS": [{"run_id": "r1", "status": "succeeded",
                                      "verdict_counts": '{"missing": 1}'}],
        "MODEL_PREVALIDATION_FINDINGS": [{"run_id": "r1", "verdict": "missing", "cited": True}],
    })
    pv = c.get("/api/registry/models/k", headers=OBO).get_json()["prevalidation"]
    assert pv["available"] is True and pv["runs"][0]["run_id"] == "r1"
    assert pv["findings"][0]["verdict"] == "missing"
    assert ("MODEL_PREVALIDATION_FINDINGS", {"catalog": "cat", "schema": "reg",
                                             "model_key": "k"}) in x.calls


def test_model_document_without_prevalidation_tables():
    c, x = client({"MODEL_INVENTORY": [{"model_key": "k"}],
                   "MODEL_PREVALIDATION_RUNS": missing_table()})
    pv = c.get("/api/registry/models/k", headers=OBO).get_json()["prevalidation"]
    assert pv == {"available": False, "runs": [], "findings": []}
    assert "MODEL_PREVALIDATION_FINDINGS" not in [n for n, _ in x.calls]


def test_rule_catalog_groups_and_counts():
    rules = [
        {"pack": "osfi-e23", "pack_version": "1", "guideline": "E23", "rule_id": "b",
         "requirement": "3.6", "requirement_title": "Monitoring", "status": "active"},
        {"pack": "osfi-e23", "pack_version": "1", "guideline": "E23", "rule_id": "a",
         "requirement": "2.1", "requirement_title": "Inventory", "status": "active"},
        {"pack": "osfi-e23", "pack_version": "1", "guideline": "E23", "rule_id": "c",
         "requirement": "3.10", "requirement_title": "Later", "status": "proposed"},
    ]
    c, _ = client({"RULE_CATALOG": rules,
                   "RULE_FAILURES": [{"rule_id": "b", "models_failing": 2, "sev_rank": 3}]})
    body = c.get("/api/rules/catalog", headers=OBO).get_json()
    (g,) = body["guidelines"]
    assert [q["requirement"] for q in g["requirements"]] == ["2.1", "3.6", "3.10"]
    monitoring = g["requirements"][1]["rules"][0]
    assert (monitoring["models_failing"], monitoring["worst_severity"]) == (2, "high")
    assert g["requirements"][0]["rules"][0]["models_failing"] == 0


def test_rule_catalog_unavailable():
    c, _ = client({"RULE_CATALOG": missing_table()})
    assert c.get("/api/rules/catalog", headers=OBO).get_json() == {"available": False,
                                                                     "guidelines": []}


def test_candidates():
    c, _ = client({"RULE_CANDIDATES": [{"candidate_id": "1", "status": "proposed"}]})
    body = c.get("/api/rules/candidates", headers=OBO).get_json()
    assert body == {"available": True, "candidates": [{"candidate_id": "1", "status": "proposed"}]}


def test_signoff_queue_counts_and_filter():
    rows = [{"model_key": "a", "signoff_state": "pending"},
            {"model_key": "b", "signoff_state": "approved"},
            {"model_key": "c", "signoff_state": "pending"}]
    c, _ = client({"SIGNOFF_QUEUE": rows})
    body = c.get("/api/signoff/queue?state=pending", headers=OBO).get_json()
    assert body["counts"]["pending"] == 2 and body["counts"]["approved"] == 1
    assert [r["model_key"] for r in body["items"]] == ["a", "c"]
    assert c.get("/api/signoff/queue?state=bogus", headers=OBO).status_code == 400


def test_only_ask_and_signoff_decisions_accept_writes():
    app = make_app(FakeExecutor())
    allowed = {"/api/ask", "/api/signoff/decisions", "/api/signoff/exemptions",
               "/api/appetite/remediations", "/api/appetite/board-reports",
               "/api/signoff/conditions/met", "/api/frameworks/attestations",
               "/api/signoff/submissions"}
    for rule in app.url_map.iter_rules():
        if rule.rule.startswith("/api/") and rule.rule not in allowed:
            assert not (rule.methods & {"POST", "PUT", "PATCH", "DELETE"}), rule.rule
        if rule.rule in allowed:
            assert not (rule.methods & {"PUT", "PATCH", "DELETE"}), rule.rule


def test_api_docs_are_off_unless_turned_on(monkeypatch):
    monkeypatch.delenv("MRM_API_DOCS", raising=False)
    c, _ = client()
    assert c.get("/").status_code == 200
    assert c.get("/swagger.json").status_code == 404
    assert c.get("/swagger").status_code == 404
    for value in ("0", "true", "yes", ""):  # only the explicit "1" turns them on
        monkeypatch.setenv("MRM_API_DOCS", value)
        assert client()[0].get("/swagger.json").status_code == 404, value
    monkeypatch.setenv("MRM_API_DOCS", "1")
    c, _ = client()
    assert c.get("/swagger.json").status_code == 200
    assert c.get("/swagger").status_code == 200


# --- genie ----------------------------------------------------------------------------------

def _genie_message():
    att_text = NS(attachment_id="t1", text=NS(content="Two models."), query=None,
                  suggested_questions=None)
    att_query = NS(attachment_id="q1", text=None,
                   query=NS(query="SELECT 1", description="Counts models"),
                   suggested_questions=NS(questions=["And by owner?"]))
    return NS(conversation_id="conv1", message_id="m1", id="m1", status=NS(value="COMPLETED"),
              attachments=[att_text, att_query], error=None)


def _genie_result():
    cols = [NS(name="model_key"), NS(name="n")]
    return NS(statement_response=NS(manifest=NS(schema=NS(columns=cols)),
                                    result=NS(data_array=[["a", "1"], ["b", "2"]])))


def test_ask_not_set_up():
    fc = FakeClient(schemas=FakeSchemas({}))
    c, _ = client({"DESCRIBE_SCHEMA": []}, fc)
    body = c.post("/api/ask", json={"question": "hi"}, headers=OBO).get_json()
    assert body["available"] is False


def test_ask_round_trip():
    genie = FakeGenie(_genie_message(), _genie_result())
    fc = FakeClient(genie=genie, schemas=FakeSchemas({"osfi_mrm.genie_space_id": "abcdef0123"}))
    c, _ = client({}, fc)
    body = c.post("/api/ask", json={"question": "How many models?"}, headers=OBO).get_json()
    assert body["available"] is True
    assert body["text"] == ["Two models."] and body["sql"] == "SELECT 1"
    assert body["columns"] == ["model_key", "n"] and body["rows"] == [["a", "1"], ["b", "2"]]
    assert body["suggested_questions"] == ["And by owner?"]
    c.post("/api/ask", json={"question": "more", "conversation_id": "conv1"}, headers=OBO)
    assert genie.calls == [("start", "abcdef0123", "How many models?"),
                           ("continue", "abcdef0123", "conv1", "more")]


def test_ask_space_id_falls_back_to_describe_schema():
    genie = FakeGenie(_genie_message(), _genie_result())
    fc = FakeClient(genie=genie, schemas=FakeSchemas(error=RuntimeError("scope")))
    describe = [{"database_description_item": "Properties",
                 "database_description_value": "((osfi_mrm.genie_space_id,abcdef0123),"
                                               "(osfi_mrm.managed,true))"}]
    c, _ = client({"DESCRIBE_SCHEMA": describe}, fc)
    body = c.post("/api/ask", json={"question": "q"}, headers=OBO).get_json()
    assert body["available"] is True
    assert genie.calls[0][1] == "abcdef0123"


@pytest.mark.parametrize("payload", [{}, {"question": "  "}, {"question": "x" * 2001},
                                     {"question": "q", "conversation_id": 5}])
def test_ask_validates_input(payload):
    c, _ = client()
    assert c.post("/api/ask", json=payload, headers=OBO).status_code == 400


def test_ask_requires_token():
    c, _ = client()
    assert c.post("/api/ask", json={"question": "q"}).status_code == 401


# --- result conversion ----------------------------------------------------------------------

def test_rows_from_response_converts_types_and_chunks():
    def col(name, t):
        return NS(name=name, type_name=NS(value=t))

    manifest = NS(schema=NS(columns=[col("k", "STRING"), col("n", "BIGINT"),
                                     col("x", "DOUBLE"), col("a", "ARRAY"), col("b", "BOOLEAN")]))
    first = NS(data_array=[["a", "1", "0.5", '["t1","t2"]', "true"]], next_chunk_index=1)
    second = NS(data_array=[["b", None, None, None, "false"]], next_chunk_index=None)
    rows = rows_from_response(NS(manifest=manifest, result=first), lambda i: second)
    assert rows == [{"k": "a", "n": 1, "x": 0.5, "a": ["t1", "t2"], "b": True},
                    {"k": "b", "n": None, "x": None, "a": None, "b": False}]


def test_overview_lists_retired_models():
    retired = [{"model_key": "cat.s.old", "versions": '[{"v":"1"},{"v":"2"}]',
                "lineage": '[{"edge_type":"table"}]', "reason": "left_scope"}]
    c, _ = client({"SCORECARD": SCORECARD, "RETIRED_MODELS": retired})
    body = c.get("/api/registry/overview", headers=OBO).get_json()
    assert body["kpis"]["retired"] == 1
    r = body["retired"][0]
    assert r["n_versions"] == 2 and r["n_dependencies"] == 1 and "lineage" not in r


def test_overview_tolerates_missing_retired_table():
    c, _ = client({"SCORECARD": SCORECARD, "RETIRED_MODELS": missing_table("retired_models")})
    body = c.get("/api/registry/overview", headers=OBO).get_json()
    assert body["retired"] == [] and body["kpis"]["retired"] == 0



def test_tier_policy_for_matches_the_models_tier():
    from mrm_app.signoff import details_of, tier_policy_for

    pol = [{"tier": "tier_1", "review_interval_days": 365}, {"tier": "tier_2"}]
    tier = details_of({"details": '{"risk_tier":"TIER_1"}'}).get("risk_tier")
    assert tier_policy_for(pol, tier)["review_interval_days"] == 365
    assert tier_policy_for(pol, details_of({"details": "{}"}).get("risk_tier")) is None


def test_guideline_locate_binds_the_phrase():
    c, ex = client({"GUIDELINE_LOCATE": [{"element_id": 42, "page_id": 3}]})
    g = "CA_OSFI_E-23_Model-Risk-Management_2027"
    r = c.get(f"/api/guidelines/locate?guideline={g}&q=inclusive%20of%20decommissioned%25",
              headers=OBO)
    assert r.status_code == 200 and r.get_json()["element_id"] == 42
    _, params = next(x for x in ex.calls if x[0] == "GUIDELINE_LOCATE")
    assert params["phrase"] == "inclusive of decommissioned" and params["guideline"] == g
    assert c.get(f"/api/guidelines/locate?guideline={g}&q=ab", headers=OBO).status_code == 400
    c2, _ = client({"GUIDELINE_LOCATE": []})
    assert c2.get(f"/api/guidelines/locate?guideline={g}&q=nothing%20here",
                  headers=OBO).status_code == 404


def test_appetite_endpoint_groups_trend_and_counts():
    limits = [{"limit_id": "a", "status": "breach", "blocking": True},
              {"limit_id": "b", "status": "within", "blocking": False}]
    hist = [{"limit_id": "a", "snapshot_at": "t1", "actual": 1.0, "status": "breach"}]
    c, _ = client({"APPETITE_STATUS": limits, "APPETITE_HISTORY": hist})
    body = c.get("/api/appetite", headers=OBO).get_json()
    assert body["breached"] == 1 and body["blocking"] == 1
    assert body["limits"][0]["trend"][0]["actual"] == 1.0 and body["limits"][1]["trend"] == []
    c2, _ = client({"APPETITE_STATUS": missing_table("appetite_status")})
    assert c2.get("/api/appetite", headers=OBO).get_json()["available"] is False


def test_model_evaluations_preserve_revision_history_separate_from_prevalidation():
    rows = [{"model_version": "config-a", "model_class": "model_service", "outcome": "fail"},
            {"model_version": "config-b", "model_class": "model_service", "outcome": "pass"}]
    c, executor = client({"MODEL_INVENTORY": [{"model_key": "cat.s.service"}],
                          "MODEL_EVALUATIONS": rows})
    body = c.get('/api/registry/models/cat.s.service', headers=OBO).get_json()
    assert body['evaluations'] == {'available': True, 'runs': rows}
    assert body['prevalidation']['runs'] == []
    assert any(params.get('model_key') == 'cat.s.service'
               for name, params in executor.calls if name == 'MODEL_EVALUATIONS')
    c, _ = client({"MODEL_INVENTORY": [{"model_key": "cat.s.service"}],
                   "MODEL_EVALUATIONS": missing_table()})
    body = c.get('/api/registry/models/cat.s.service', headers=OBO).get_json()
    assert body['evaluations'] == {'available': False, 'runs': []}

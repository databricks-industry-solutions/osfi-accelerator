"""Tests for osfi_mrm.harvest.assemble — pure assembler for MRM registry records.
"""

from osfi_mrm.harvest.assemble import (
    build_inventory_record,
    build_lineage_edges,
    build_monitoring_snapshots,
    model_key,
)

TS = "2026-09-12T00:00:00"


def test_model_key_registered_vs_unregistered():
    assert model_key("c", "s", registered_model_name="c.s.pd_classifier") == "c.s.pd_classifier"
    k = model_key("c", "s", experiment_name="/Shared/mrm_ex_claims_glm", experiment_id="e1")
    assert k == "c.s.exp:mrm_ex_claims_glm@e1"


def test_experiment_key_requires_the_experiment_id():
    import pytest

    with pytest.raises(ValueError, match="experiment-only model_key needs experiment_id"):
        model_key("c", "s", experiment_name="/Shared/mrm_ex_claims_glm")


def test_unregistered_inventory_has_null_registry_anchor():
    run = {"run_id": "r1", "experiment_id": "e1",
           "tags": {"registration_status": "unregistered", "model_type": "glm_poisson"},
           "params": {}, "metrics": {}, "dataset_inputs": []}
    rec = build_inventory_record(catalog="c", schema="mrm_ex_claims_glm", use_case="claims_glm",
                                 registry=None, run=run, harvested_at=TS)
    assert rec["registered_model_name"] is None
    assert rec["model_version"] is None
    assert rec["registration_status"] == "unregistered"
    assert rec["model_type"] == "glm_poisson"
    assert rec["run_id"] == "r1"


def test_model_of_models_edge_is_asserted():
    run = {"run_id": "r3", "experiment_id": "e3",
           "tags": {"upstream_models": "models:/c.s.claim_severity@champion", "model_type": "simulation"},
           "dataset_inputs": [{"name": "severity_predictions", "delta_table_name": "c.s.severity_predictions",
                               "source_type": "delta_table", "context": "upstream_model_output"}]}
    edges = build_lineage_edges(model_key="c.s.capital_sim", run=run, harvested_at=TS)
    model_edges = [e for e in edges if e["edge_type"] == "model"]
    assert len(model_edges) == 1
    assert model_edges[0]["provenance"] == "asserted"
    assert model_edges[0]["target"] == "models:/c.s.claim_severity@champion"
    data_edges = [e for e in edges if e["edge_type"] == "data"]
    assert data_edges[0]["provenance"] == "native"
    assert data_edges[0]["target"] == "c.s.severity_predictions"


def test_upstream_edge_reads_prefixed_run_tag_then_registry_tags():
    run = {"run_id": "r3", "tags": {"mrm_upstream_models": "models:/c.s.a@champion"}}
    edges = build_lineage_edges(model_key="m", run=run,
                                registry_tags={"mrm_upstream_models": "models:/c.s.b@champion"},
                                harvested_at=TS)
    assert [(e["edge_type"], e["target"], e["context"]) for e in edges] == [
        ("model", "models:/c.s.a@champion", "upstream_model")]
    edges = build_lineage_edges(model_key="m", run={"run_id": "r3", "tags": {}},
                                registry_tags={"mrm_upstream_models": "models:/c.s.b@champion"},
                                harvested_at=TS)
    assert [(e["edge_type"], e["target"], e["provenance"]) for e in edges] == [
        ("model", "models:/c.s.b@champion", "asserted")]


def test_agent_resources_in_details_and_edges():
    resources = {"databricks": {"serving_endpoint": [{"name": "databricks-claude-sonnet-4-6"}],
                                "function": [{"name": "c.s.lookup_underwriting_policy"},
                                             {"name": "c.s.evaluate_applicant"}]}}
    rec = build_inventory_record(catalog="c", schema="mrm_ex_uw_agent", use_case="uw_agent",
                                 registry={"name": "c.s.uw_agent", "champion_version": "4",
                                           "tags": {"model_type": "agent"}},
                                 run={"run_id": "r4", "experiment_id": "e4", "tags": {}, "dataset_inputs": []},
                                 resources=resources, harvested_at=TS)
    assert rec["model_type"] == "agent"
    assert rec["champion_version"] == "4"
    # resources round-trips into details
    assert rec["details"]["resources"]["databricks"]["function"][1]["name"] == "c.s.evaluate_applicant"
    edges = build_lineage_edges(model_key="c.s.uw_agent", resources=resources, harvested_at=TS)
    targets = {e["target"] for e in edges if e["edge_type"] == "model"}
    assert "databricks-claude-sonnet-4-6" in targets
    assert "c.s.evaluate_applicant" in targets
    assert all(e["provenance"] == "asserted" for e in edges)


def test_eval_metrics_become_snapshots():
    snaps = build_monitoring_snapshots(model_key="c.s.uw_agent",
        eval_metrics={"stays_advisory/mean": 1.0, "correctness/mean": 1.0}, harvested_at=TS)
    names = {s["metric_name"]: s for s in snaps}
    assert names["stays_advisory/mean"]["source"] == "genai_eval"
    assert names["stays_advisory/mean"]["metric_value"] == 1.0


def test_unregistered_inventory_key_matches_canonical_experiment_key():
    # The inventory model_key for an unregistered model must equal model_key()
    # computed from the experiment path, so it joins to its edges/snapshots.
    run = {"run_id": "r1", "experiment_id": "e1",
           "tags": {"registration_status": "unregistered"}, "dataset_inputs": []}
    rec = build_inventory_record(catalog="c", schema="s", use_case="claims_glm",
                                 registry=None, run=run,
                                 experiment_name="/Shared/mrm_ex_claims_glm", harvested_at=TS)
    assert rec["model_key"] == model_key("c", "s", experiment_name="/Shared/mrm_ex_claims_glm",
                                         experiment_id="e1")
    assert rec["model_key"] == "c.s.exp:mrm_ex_claims_glm@e1"


def test_model_type_from_version_tag_and_no_llm_endpoint_fallback():
    # model_type lives at the VERSION level (agent), not registered-model level;
    # and endpoint_name must NOT fall back to a resources LLM endpoint.
    resources = {"databricks": {"serving_endpoint": [{"name": "databricks-claude-sonnet-4-6"}],
                                "function": [{"name": "c.s.lookup_underwriting_policy"}]}}
    rec = build_inventory_record(
        catalog="c", schema="mrm_ex_uw_agent", use_case="uw_agent",
        registry={"name": "c.s.uw_agent", "champion_version": "4",
                  "tags": {}, "version_tags": {"model_type": "agent"}},
        run={"run_id": "r4", "experiment_id": "e4", "tags": {}, "dataset_inputs": []},
        resources=resources, harvested_at=TS)
    assert rec["model_type"] == "agent"          # from version_tags
    assert rec["endpoint_name"] is None          # NOT the LLM resource endpoint

def test_model_type_from_registered_model_tag():
    rec = build_inventory_record(
        catalog="c", schema="mrm_ex_capital_sim", use_case="capital_sim",
        registry={"name": "c.s.capital_sim", "champion_version": "3",
                  "tags": {"model_type": "simulation"}, "version_tags": {}},
        run={"run_id": "r3", "experiment_id": "e3", "tags": {}, "dataset_inputs": []},
        harvested_at=TS)
    assert rec["model_type"] == "simulation"

def test_own_endpoint_used_when_serving_present():
    rec = build_inventory_record(
        catalog="c", schema="mrm_ex_credit_pd", use_case="credit_pd",
        registry={"name": "c.s.pd_classifier", "champion_version": "3", "tags": {}, "version_tags": {}},
        run={"run_id": "r2", "experiment_id": "e2", "tags": {}, "dataset_inputs": []},
        serving={"name": "dev_x_mrm-credit-pd-dev", "inference_table": "c.s.pd_inference_payload"},
        harvested_at=TS)
    assert rec["endpoint_name"] == "dev_x_mrm-credit-pd-dev"
    assert rec["inference_table"] == "c.s.pd_inference_payload"


def test_unregistered_owner_and_type_from_namespaced_run_tags():
    rec = build_inventory_record(
        catalog="c", schema="s", use_case="claims",
        run={"run_id": "r", "experiment_id": "e", "params": {}, "metrics": {}, "dataset_inputs": [],
             "tags": {"mrm_owner": "actuarial", "mrm_model_type": "glm",
                      "registration_status": "unregistered"}},
        experiment_name="/x/claims", harvested_at="2026-01-01",
    )
    assert (rec["owner"], rec["model_type"], rec["registration_status"]) == (
        "actuarial", "glm", "unregistered")


def test_risk_tier_written_to_details():
    rec = build_inventory_record(catalog="c", schema="s", use_case="u", experiment_name="/x/e",
                                 model_key_override="c.s.exp:e@1", risk_tier="tier_2",
                                 harvested_at="2026-01-01")
    assert rec["details"]["risk_tier"] == "tier_2"

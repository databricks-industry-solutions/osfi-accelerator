"""Versioned identities and immutable performance evidence across all model classes."""

from datetime import UTC, datetime
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from osfi_mrm.evaluations import evaluation_record, record_evaluation
from osfi_mrm.harvest.assemble import build_inventory_record
from osfi_mrm.harvest.readers import read_registry
from osfi_mrm.model_classes import (
    ModelIdentity,
    register_service_model,
    require_approval,
    tag_registered_model,
)
from osfi_mrm.registry.ops import model_purge_statements
from osfi_mrm.registry.schema import registry_ddl
from tests.unit.osfi_mrm.fakes import FakeClient


def identity(kind="mlflow_ml", version="2"):
    return ModelIdentity(
        "c.s.model",
        version,
        kind,
        "risk-owner",
        "system.ai.provider-model" if kind == "model_service" else "endpoint",
    )


def evidence(kind="mlflow_ml", version="2"):
    return {
        "identity": identity(kind, version),
        "run_id": " run-1 ",
        "dataset_uri": "runs:/run-1/data",
        "dataset_digest": "sha256:fixture",
        "metrics": {"accuracy": 0.8},
        "artifacts": ["runs:/run-1/evaluation.json"],
        "outcome": "pass",
        "evaluator": "benchmark.v1",
        "thresholds": {"accuracy_min": 0.75},
    }


@pytest.mark.parametrize("kind", ["mlflow_ml", "custom_llm", "model_service"])
def test_all_classes_record_versioned_evidence_without_approval(kind):
    row = evaluation_record(**evidence(kind), now=datetime(2026, 1, 1, tzinfo=UTC))
    assert row["model_class"] == kind and row["model_version"] == "2"
    assert row["run_uri"] == "runs:/run-1"
    assert row["outcome"] == "pass" and "approval" not in row
    assert "accuracy" in row["metrics"] and row["dataset_digest"] == "sha256:fixture"


@pytest.mark.parametrize(
    "over",
    [
        {"metrics": {"x": float("nan")}},
        {"metrics": {"x": float("inf")}},
        {"metrics": {}},
        {"artifacts": []},
        {"outcome": "approved"},
        {"dataset_uri": ""},
    ],
)
def test_incomplete_or_nonfinite_performance_evidence_fails(over):
    with pytest.raises(ValueError):
        evaluation_record(**(evidence() | over))


def test_errors_remain_errors_with_no_fabricated_metrics():
    row = evaluation_record(**(evidence() | {"metrics": {}, "artifacts": [], "outcome": "error"}))
    assert row["metrics"] == "{}" and row["outcome"] == "error"


def test_record_is_insert_only_and_attributes_actor_in_database():
    spark = Mock()
    payload = evidence("model_service", "revision';--")
    event = record_evaluation(spark, "c", "s", **payload)
    statement = spark.sql.call_args.args[0]
    params = spark.sql.call_args.kwargs["args"]
    assert statement.startswith("INSERT INTO c.s.evaluation_runs")
    assert "current_user()" in statement and "revision';--" not in statement
    assert params["model_version"] == "revision';--" and params["evaluation_id"] == event
    assert "recorded_by" not in params
    assert not any("evaluation_runs" in q for q in model_purge_statements("c", "s"))
    assert "'delta.appendOnly' = 'true'" in next(
        q for q in registry_ddl("c", "s") if ".evaluation_runs " in q
    )


@pytest.mark.parametrize("kind", ["mlflow_ml", "custom_llm", "model_service"])
def test_exact_revision_gate_fails_closed_and_binds_values(kind):
    spark = Mock()
    spark.sql.return_value.collect.return_value = [{"approved": False}]
    with pytest.raises(RuntimeError, match="exact model revision"):
        require_approval(spark, "c", "s", identity(kind))
    assert spark.sql.call_args.kwargs["args"]["model_version"] == "2"
    spark.sql.return_value.collect.return_value = [{"approved": True}]
    require_approval(spark, "c", "s", identity(kind))


def test_artifact_tags_belong_to_exact_version_and_service_tags_to_anchor():
    client = Mock()
    tag_registered_model(client, identity("custom_llm"))
    assert client.set_model_version_tag.call_count == 2
    client.set_registered_model_tag.assert_not_called()
    tag_registered_model(client, identity("model_service", "config-sha"))
    assert client.set_registered_model_tag.call_count == 3


@pytest.mark.parametrize("target", ["system.ai.", ".ai.model", "system.ai.model;drop", "model"])
def test_invalid_service_targets_fail(target):
    with pytest.raises(ValueError, match="three-part"):
        ModelIdentity("c.s.anchor", "config-sha", "model_service", "owner", target)


def test_service_anchor_revision_harvests_without_fake_artifact_version():
    client = FakeClient(
        models={
            "c.s.anchor": {
                "tags": {
                    "mrm_model_class": "model_service",
                    "mrm_model_revision": "config-sha",
                    "mrm_serving_target": "system.ai.provider-model",
                }
            }
        }
    )
    registry = read_registry(client, "c.s.anchor")
    assert registry["model_version"] == "config-sha"
    assert registry["champion_version"] is None and registry["run_id"] is None
    inventory = build_inventory_record(
        catalog="c", schema="s", use_case="service", registry=registry, harvested_at="2026-01-01"
    )
    assert inventory["details"]["model_class"] == "model_service"
    assert inventory["details"]["serving_target"] == "system.ai.provider-model"


def test_anchor_revision_updates_only_same_service_and_keeps_history():
    from mlflow.exceptions import MlflowException
    from mlflow.protos.databricks_pb2 import RESOURCE_ALREADY_EXISTS

    client, workspace = Mock(), Mock()
    client.create_registered_model.side_effect = MlflowException(
        "exists", error_code=RESOURCE_ALREADY_EXISTS
    )
    client.get_registered_model.return_value = NS(
        tags={"mrm_model_class": "model_service", "mrm_serving_target": "system.ai.model"}
    )
    updated = register_service_model(
        "c.s.anchor",
        "system.ai.model",
        "new-sha",
        "owner",
        "reviewed use",
        client=client,
        w=workspace,
    )
    assert updated.model_version == "new-sha"
    client.set_registered_model_tag.assert_any_call("c.s.anchor", "mrm_model_revision", "new-sha")
    client.get_registered_model.return_value = NS(tags={"mrm_model_class": "mlflow_ml"})
    with pytest.raises(ValueError, match="not an anchor"):
        register_service_model(
            "c.s.anchor",
            "system.ai.model",
            "bad",
            "owner",
            "reviewed use",
            client=client,
            w=workspace,
        )

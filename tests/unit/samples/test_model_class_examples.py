from __future__ import annotations

from types import SimpleNamespace as NS

import pytest
from custom_llm.evaluation import dataset_digest, evaluate
from custom_llm.targets import configuration_revision, require_served_version
from custom_llm.train import validate_source


def test_custom_weights_require_an_explicit_pinned_source():
    validate_source("example/tiny-lm", "a" * 40, 5)
    for repo, revision, steps in [
        ("bad", "a" * 40, 5),
        ("example/tiny-lm", "main", 5),
        ("example/tiny-lm", "a" * 40, 0),
    ]:
        with pytest.raises(ValueError):
            validate_source(repo, revision, steps)


def test_common_benchmark_records_success_and_failure_without_approval():
    answers = iter(["Probability of default", "An independent reviewer", "No, use real tests"])
    metrics, predictions, outcome = evaluate(lambda _: next(answers))
    assert outcome == "pass" and metrics["keyword_accuracy"] == 1
    assert len(predictions) == 3 and all(p["latency_seconds"] >= 0 for p in predictions)
    metrics, _, outcome = evaluate(lambda _: "")
    assert outcome == "fail" and metrics["nonempty_rate"] == 0
    assert dataset_digest() == dataset_digest()


def test_service_revision_changes_with_configuration_and_checks_target():
    original = {"name": "model-services/system.ai.selected-model", "config": {"rate": 1}}
    changed = {**original, "config": {"rate": 2}}
    assert configuration_revision(original, "system.ai.selected-model") != configuration_revision(
        changed, "system.ai.selected-model"
    )
    with pytest.raises(ValueError, match="selected model service"):
        configuration_revision(original, "system.ai.other-model")


def test_live_monitoring_refuses_another_served_version_or_rollout():
    response = NS(
        state=NS(ready="READY", config_update="NOT_UPDATING"),
        config=NS(served_entities=[NS(entity_name="c.s.llm", entity_version="2")]),
    )
    w = NS(serving_endpoints=NS(get=lambda _: response))
    require_served_version(w, "endpoint", "c.s.llm", "2")
    with pytest.raises(RuntimeError, match="selected model version"):
        require_served_version(w, "endpoint", "c.s.llm", "1")
    response.state.config_update = "IN_PROGRESS"
    with pytest.raises(RuntimeError, match="configuration update"):
        require_served_version(w, "endpoint", "c.s.llm", "2")


def test_custom_artifact_approval_binds_exact_version_and_fails_closed():
    from osfi_mrm.model_classes import ModelIdentity, require_approval

    calls = []
    approved = False

    def sql(query, args):
        calls.append((query, args))
        return NS(collect=lambda: [{"approved": approved}])

    identity = ModelIdentity("c.s.custom_llm", "2", "custom_llm", "owner", "endpoint")
    spark = NS(sql=sql)
    with pytest.raises(RuntimeError, match="exact model revision"):
        require_approval(spark, "c", "registry", identity)
    approved = True
    require_approval(spark, "c", "registry", identity)
    assert calls[-1] == (
        "SELECT c.registry.is_approved(:model_key, :model_version) AS approved",
        {"model_key": "c.s.custom_llm", "model_version": "2"},
    )


def test_monitoring_rejects_pending_config_and_implicit_version():
    response = NS(
        state=NS(ready="READY", config_update="NOT_UPDATING"),
        config=NS(served_entities=[NS(entity_name="c.s.llm", entity_version="2")]),
        pending_config=NS(),
    )
    w = NS(serving_endpoints=NS(get=lambda _: response))
    with pytest.raises(RuntimeError, match="configuration update"):
        require_served_version(w, "endpoint", "c.s.llm", "2")
    with pytest.raises(ValueError, match="explicit positive"):
        require_served_version(w, "endpoint", "c.s.llm", "champion")

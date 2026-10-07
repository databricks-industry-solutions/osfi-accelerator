import pytest

pytest.importorskip("mlflow.genai")

from osfi_mrm.assistant.evaluation import build_eval_dataset


def test_dataset_uses_the_supplied_model_key():
    data = build_eval_dataset("c.s.exp:claims_glm")
    assert "c.s.exp:claims_glm" in data[0]["inputs"]["query"]
    assert data[0]["expectations"]["expected_facts"] == ["registration", "unregistered"]
    assert len(data) == 4


def test_dataset_without_unregistered_model_drops_that_item():
    data = build_eval_dataset(None)
    assert len(data) == 3
    assert all("exp:" not in d["inputs"]["query"] for d in data)

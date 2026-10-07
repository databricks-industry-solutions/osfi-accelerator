from underwriting_agent.eval_data import build_eval_dataset


def test_dataset_shape():
    data = build_eval_dataset()
    assert len(data) >= 5
    for item in data:
        assert set(item.keys()) == {"inputs", "expectations"}
        assert "query" in item["inputs"]
        assert isinstance(item["inputs"]["query"], str)
        assert isinstance(item["expectations"]["expected_facts"], list)
        assert len(item["expectations"]["expected_facts"]) >= 1


def test_dataset_covers_fico_threshold():
    queries = " ".join(item["inputs"]["query"].lower() for item in build_eval_dataset())
    assert "fico" in queries or "credit score" in queries

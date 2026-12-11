"""An explicit version must pass the approval gate before the walkthrough deploys it."""

from types import SimpleNamespace

import pytest
from credit_pd.lifecycle import require_approval


class Spark:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def sql(self, query, args):
        self.calls.append((query, args))
        return SimpleNamespace(collect=lambda: self.rows)


@pytest.mark.parametrize(
    "rows", [[], [{"approved": False}], [{"approved": None}], [{"approved": "true"}]]
)
def test_missing_or_invalid_approval_blocks_serving(rows):
    with pytest.raises(RuntimeError, match="Deployment blocked"):
        require_approval(Spark(rows), "catalog", "registry", "catalog.samples.model", "2")


def test_gate_binds_the_exact_model_and_version():
    spark = Spark([{"approved": True}])
    require_approval(spark, "catalog", "registry", "catalog.samples.model", "2")
    assert spark.calls == [
        (
            "SELECT catalog.registry.is_approved(:model_key, :model_version) AS approved",
            {"model_key": "catalog.samples.model", "model_version": "2"},
        )
    ]


@pytest.mark.parametrize("version", ["", "latest", "champion", "0", "1 OR TRUE"])
def test_gate_rejects_implicit_versions_before_query(version):
    spark = Spark([])
    with pytest.raises(ValueError, match="explicit positive"):
        require_approval(spark, "catalog", "registry", "catalog.samples.model", version)
    assert spark.calls == []

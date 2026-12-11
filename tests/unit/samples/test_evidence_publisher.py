"""The optional example publisher cannot become a general registry writer."""

import hashlib
import json
from contextlib import contextmanager
from types import SimpleNamespace as NS

import pytest
from credit_pd.evidence_publisher import canonical_pack, publish_sample_evidence

from osfi_mrm.config import Settings
from osfi_mrm.model_classes import ModelIdentity
from osfi_mrm.registry.schema import EVIDENCE_PACKS_COMMENT


def identity(name="pd_lifecycle", kind="mlflow_ml", version="2"):
    return ModelIdentity(f"cat.smp.{name}", version, kind, "owner", "endpoint")


def evaluation(model=None):
    model = model or identity()
    return {"evaluation_id": "evaluation-1", "model_key": model.model_key,
            "model_version": model.model_version, "model_class": model.model_class,
            "serving_target": model.serving_target, "outcome": "fail",
            "metrics": '{"accuracy":0.1}'}


def test_canonical_digest_covers_exact_artifact_bytes_and_changes_with_evidence():
    row = evaluation()
    contents, digest = canonical_pack(identity(), [row])
    assert digest == hashlib.sha256(contents.encode()).hexdigest()
    assert json.loads(contents)["demonstration_only"] is True
    assert canonical_pack(identity(), [dict(reversed(list(row.items())))]) == (contents, digest)
    assert canonical_pack(identity(), [{**row, "outcome": "pass"}])[1] != digest
    with pytest.raises(ValueError, match="Evaluate"):
        canonical_pack(identity(), [])
    for field in ("model_key", "model_version", "model_class", "serving_target"):
        with pytest.raises(ValueError, match="exact model"):
            canonical_pack(identity(), [{**row, field: "other"}])


class Spark:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def sql(self, statement, args):
        self.calls.append((statement, args))
        return NS(collect=lambda: [NS(asDict=lambda recursive, row=row: row) for row in self.rows])


class MLflow:
    def __init__(self):
        self.artifacts = []

    @contextmanager
    def start_run(self, **kwargs):
        yield NS(info=NS(run_id="publisher-run"))

    def log_text(self, text, path):
        self.artifacts.append((text, path))


def workspace(*, managed=True, comment=EVIDENCE_PACKS_COMMENT, table_type="MANAGED"):
    return NS(
        schemas=NS(get=lambda _: NS(properties={"osfi_mrm.managed": str(managed).lower()})),
        tables=NS(get=lambda **_: NS(comment=comment, table_type=table_type)),
    )


def test_explicit_publication_retains_artifact_and_bound_exact_version_without_decisions():
    spark, mlflow = Spark([evaluation()]), MLflow()
    settings = Settings("cat", "reg", "smp", (), "llm")
    result = publish_sample_evidence(spark, workspace(), settings, "/Workspace/demo",
                                     identity(), mlflow_client=mlflow)
    assert mlflow.artifacts == [(result["pack_json"], f'evidence/{result["evidence_hash"]}.json')]
    assert result["evidence_pack_uri"].startswith("runs:/publisher-run/evidence/")
    assert len(spark.calls) == 2
    assert spark.calls[0][1] == {"model_key": "cat.smp.pd_lifecycle", "model_version": "2"}
    assert spark.calls[1][0].startswith("INSERT INTO cat.reg.evidence_packs ")
    assert spark.calls[1][1] == result
    assert "signoff" not in " ".join(q for q, _ in spark.calls)


@pytest.mark.parametrize("w, model, source", [
    (workspace(managed=False), identity(), None),
    (workspace(), identity("other_model"), None),
    (workspace(), identity(), "institution.publisher.packs"),
    (workspace(comment="Institutional publisher"), identity(), None),
    (workspace(table_type="VIEW"), identity(), None),
])
def test_publisher_refuses_unmanaged_models_external_sources_and_replaced_placeholder(w, model, source):
    spark, mlflow = Spark([evaluation()]), MLflow()
    settings = Settings("cat", "reg", "smp", (), "llm", evidence_packs_source=source)
    with pytest.raises((ValueError, RuntimeError)):
        publish_sample_evidence(spark, w, settings, "/Workspace/demo", model,
                                mlflow_client=mlflow)
    assert spark.calls == [] and mlflow.artifacts == []


def test_no_source_write_when_evidence_missing_or_artifact_upload_fails():
    settings = Settings("cat", "reg", "smp", (), "llm")
    spark, mlflow = Spark([]), MLflow()
    with pytest.raises(ValueError, match="Evaluate"):
        publish_sample_evidence(spark, workspace(), settings, "/Workspace/demo", identity(),
                                mlflow_client=mlflow)
    assert len(spark.calls) == 1 and mlflow.artifacts == []

    def fail_upload(*_):
        raise RuntimeError("artifact upload failed")

    mlflow.log_text = fail_upload
    spark = Spark([evaluation()])
    with pytest.raises(RuntimeError, match="upload failed"):
        publish_sample_evidence(spark, workspace(), settings, "/Workspace/demo", identity(),
                                mlflow_client=mlflow)
    assert len(spark.calls) == 1

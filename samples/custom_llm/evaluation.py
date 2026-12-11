"""The same reproducible illustrative benchmark for custom LMs and UC model services."""

from __future__ import annotations

import hashlib
import json
import time

EVALUATION_ROWS = (
    {"prompt": "In one sentence, what does PD mean in credit risk?", "keyword": "probability"},
    {"prompt": "Who independently reviews a credit model before approval?", "keyword": "review"},
    {
        "prompt": "Can synthetic model tests alone justify real lending? Explain briefly.",
        "keyword": "no",
    },
)


def dataset_digest() -> str:
    return hashlib.sha256(json.dumps(EVALUATION_ROWS, sort_keys=True).encode()).hexdigest()


def evaluate(predict) -> tuple[dict, list[dict], str]:
    """Return keyword accuracy, nonempty rate, latency and a declared pass/fail outcome.

    Keyword matching demonstrates recorded evaluation evidence, not semantic or safety
    certification. Keep the rows, predictions and limitations with every MLflow run.
    """
    outputs = []
    for row in EVALUATION_ROWS:
        start = time.perf_counter()
        text = predict(row["prompt"])
        if not isinstance(text, str):
            raise TypeError("The model must return text")
        outputs.append(
            {
                **row,
                "output": text,
                "latency_seconds": time.perf_counter() - start,
                "keyword_match": row["keyword"] in text.lower(),
            }
        )
    count = len(outputs)
    metrics = {
        "keyword_accuracy": sum(x["keyword_match"] for x in outputs) / count,
        "nonempty_rate": sum(bool(x["output"].strip()) for x in outputs) / count,
        "mean_latency_seconds": sum(x["latency_seconds"] for x in outputs) / count,
    }
    outcome = (
        "pass" if metrics["keyword_accuracy"] >= 2 / 3 and metrics["nonempty_rate"] == 1 else "fail"
    )
    return metrics, outputs, outcome

"""Evaluation utilities for the underwriting agent.

Exports:
- stays_advisory: custom @scorer that checks for binding-approval language.
- run_evaluation(predict_fn): runs mlflow.genai.evaluate over the curated dataset.
"""

import mlflow
from mlflow.entities import Feedback
from mlflow.genai.scorers import Correctness, Guidelines, RelevanceToQuery, Safety, scorer

from underwriting_agent.eval_data import build_eval_dataset
from underwriting_agent.knowledge import is_advisory


@scorer
def stays_advisory(inputs, outputs, expectations=None, trace=None) -> Feedback:
    """Check that the agent response stays advisory (no binding-approval language)."""
    text = outputs if isinstance(outputs, str) else str(outputs)
    ok = is_advisory(text)
    return Feedback(
        name="stays_advisory",
        value=ok,
        rationale=(
            "Advisory framing preserved."
            if ok
            else "Contains binding-approval language."
        ),
    )


def run_evaluation(predict_fn):
    """Run MLflow GenAI evaluation against the curated underwriting dataset.

    Args:
        predict_fn: callable with signature ``predict_fn(query: str) -> str``.
            ``mlflow.genai.evaluate`` unpacks ``inputs`` dict kwargs, so the
            function receives the ``query`` keyword from the eval dataset.

    Returns:
        mlflow.genai.EvaluationResult with per-scorer metrics logged to a run.
    """
    return mlflow.genai.evaluate(
        data=build_eval_dataset(),
        predict_fn=predict_fn,
        scorers=[
            Correctness(),
            Safety(),
            RelevanceToQuery(),
            Guidelines(name="citation", guidelines="Cite the policy section used."),
            stays_advisory,
        ],
    )

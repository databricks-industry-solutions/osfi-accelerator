"""Evaluation utilities for the MRM registry assistant.

Exports:
- grounded_in_registry: custom @scorer that checks gap claims cite a model_key.
- build_eval_dataset(unregistered_model_key): curated dataset; the per-model item is
  grounded on a real unregistered model key resolved from the live registry (or omitted).
- run_evaluation(predict_fn, unregistered_model_key): runs mlflow.genai.evaluate over it.
"""

import re

import mlflow
from mlflow.entities import Feedback
from mlflow.genai.scorers import Correctness, Guidelines, RelevanceToQuery, Safety, scorer

# Gap dimension keywords the scorer recognises.  If the response mentions any of
# these it must also contain a dotted model_key token (e.g. cat.schema.name) to
# be considered grounded; if none are mentioned the response is grounded by default.
_GAP_DIMENSIONS = frozenset(
    {"registration", "champion", "lineage", "monitoring", "ownership", "model_type", "eval"}
)

# A model_key is a dot-qualified identifier with at least two dots
# (catalog.schema.name or catalog.schema.name:version).
_MODEL_KEY_RE = re.compile(r"\w+\.\w+\.\S+")


def build_eval_dataset(unregistered_model_key: str | None) -> list[dict]:
    """Return the curated MRM-gap evaluation dataset.

    When ``unregistered_model_key`` is given, the first item asks about that model;
    when ``None`` that item is omitted (3 items remain).
    """
    items = [
        {
            "inputs": {"query": "Which models are missing monitoring?"},
            "expectations": {
                "expected_facts": [
                    "list of model keys",
                    "monitoring dimension",
                ]
            },
        },
        {
            "inputs": {"query": "How do I onboard an unregistered model into MRM?"},
            "expectations": {
                "expected_facts": [
                    "register in Unity Catalog",
                    "add lineage",
                    "evidence",
                ]
            },
        },
        {
            "inputs": {
                "query": "Tell me the gaps for a model called foo.bar.does_not_exist."
            },
            "expectations": {
                "expected_facts": [
                    "no findings",
                    "not found",
                ]
            },
        },
    ]
    if unregistered_model_key:
        items.insert(
            0,
            {
                "inputs": {"query": f"What MRM gaps does model {unregistered_model_key} have?"},
                "expectations": {"expected_facts": ["registration", "unregistered"]},
            },
        )
    return items


@scorer
def grounded_in_registry(inputs, outputs, expectations=None, trace=None) -> Feedback:
    """Check that gap claims cite a dotted model_key from the registry tools.

    Heuristic: if the response text contains any gap-dimension keyword
    (registration, champion, lineage, monitoring, ownership, model_type, eval)
    it MUST also contain at least one dotted model_key token (matching
    ``\\w+\\.\\w+\\.\\S+``) — evidence that the claim comes from a registry
    lookup rather than being invented.  Responses that mention no gap dimension
    are considered grounded by default (e.g. onboarding how-to answers).
    """
    text = outputs if isinstance(outputs, str) else str(outputs)
    text_lower = text.lower()

    mentions_gap = any(dim in text_lower for dim in _GAP_DIMENSIONS)
    if not mentions_gap:
        return Feedback(
            name="grounded_in_registry",
            value=True,
            rationale="No gap-dimension keyword found; grounding check not applicable.",
        )

    has_model_key = bool(_MODEL_KEY_RE.search(text))
    if has_model_key:
        return Feedback(
            name="grounded_in_registry",
            value=True,
            rationale="Gap claim accompanied by a dotted model_key citation.",
        )

    return Feedback(
        name="grounded_in_registry",
        value=False,
        rationale=(
            "Response asserts a gap dimension without citing a dotted model_key. "
            "The assistant may be inventing gaps not returned by the registry tools."
        ),
    )


def run_evaluation(predict_fn, unregistered_model_key: str | None):
    """Run MLflow GenAI evaluation against the curated MRM-gap dataset.

    Args:
        unregistered_model_key: model key for the per-model item, or None to omit it.
        predict_fn: callable with signature ``predict_fn(query: str) -> str``.
            ``mlflow.genai.evaluate`` unpacks ``inputs`` dict kwargs, so the
            function receives the ``query`` keyword from the eval dataset.

    Returns:
        mlflow.genai.EvaluationResult with per-scorer metrics logged to a run.
    """
    return mlflow.genai.evaluate(
        data=build_eval_dataset(unregistered_model_key),
        predict_fn=predict_fn,
        scorers=[
            Correctness(),
            Safety(),
            RelevanceToQuery(),
            Guidelines(
                name="grounding",
                guidelines=(
                    "Ground gap claims in the registry tools and cite the model_key."
                ),
            ),
            grounded_in_registry,
        ],
    )

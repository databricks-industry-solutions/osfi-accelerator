"""Fine-tune selected causal-language-model weights inside a Databricks job."""

from __future__ import annotations

import re

TRAINING_TEXT = (
    "PD means probability of default. It estimates the likelihood that a borrower defaults.",
    "Model risk review checks purpose, data, performance and limitations before approval.",
    "A credit model supports a credit officer. Synthetic examples do not justify real lending.",
)


def validate_source(repo_id: str, revision: str, steps: int = 5) -> None:
    if not isinstance(repo_id, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo_id):
        raise ValueError("source_model must identify an explicitly selected Hugging Face repo")
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("source_revision must identify a full pinned Hugging Face commit")
    if not isinstance(steps, int) or isinstance(steps, bool) or not 1 <= steps <= 20:
        raise ValueError("fine_tune_steps must be between 1 and 20 for this CPU demonstration")


def fine_tune(repo_id: str, revision: str, output_dir: str, steps: int = 5) -> dict:
    """Download pinned weights, fit synthetic text and save a self-contained artifact.

    Run only in the Databricks example job. Choose a small CPU-compatible causal LM whose
    license permits this use. No upstream API or provider service participates in inference.
    """
    validate_source(repo_id, revision, steps)
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    torch.manual_seed(17)
    tokenizer = AutoTokenizer.from_pretrained(repo_id, revision=revision, trust_remote_code=False)
    if tokenizer.pad_token is None:
        if tokenizer.eos_token is None:
            raise ValueError("Choose a tokenizer with a pad token or EOS token")
        tokenizer.pad_token = tokenizer.eos_token
    model = AutoModelForCausalLM.from_pretrained(
        repo_id, revision=revision, trust_remote_code=False
    ).to("cpu")
    encoded = tokenizer(
        list(TRAINING_TEXT), padding=True, truncation=True, max_length=128, return_tensors="pt"
    )
    labels = encoded["input_ids"].clone()
    labels[encoded["attention_mask"] == 0] = -100
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-5)
    model.train()
    loss = None
    for _ in range(steps):
        optimizer.zero_grad()
        result = model(**encoded, labels=labels)
        result.loss.backward()
        optimizer.step()
        loss = float(result.loss.detach())
    model.eval()
    model.save_pretrained(output_dir, safe_serialization=True)
    tokenizer.save_pretrained(output_dir)
    return {"training_loss": loss, "fine_tune_steps": steps}

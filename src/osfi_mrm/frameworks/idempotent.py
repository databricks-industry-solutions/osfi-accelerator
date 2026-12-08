"""Idempotent parsing: the same inputs always yield the same framework map, computed once.

Why this matters. A parse is an LLM call per chunk, and LLM output varies between calls even at
temperature 0 (two parses of the same regulation returned different requirement sets in testing).
A non-idempotent agent therefore changes a framework map, and every model's compliance status,
whenever a job is retried, a duplicate request arrives, or the runtime recovers a crashed run.
Agent Bricks' DurableAgentServer recovers at least once and says so: replayed side effects must be
idempotent. This module makes the parse idempotent at three levels:

1. **Content key.** ``content_key`` hashes everything that determines the result: the document's
   pages and headings, the control catalog, the prompt and response schema, the model, the chunk
   size, the contract version and ``ENGINE_VERSION`` (the grounding code). Same key, same map. Changing any input is the only way to get a
   new map, so a re-parse is always explicit.
2. **Result ledger.** A finished map is stored under its key, first writer wins
   (``INSERT ... ON CONFLICT DO NOTHING``); later and concurrent requests read the stored map.
3. **Model-call ledger.** Every model response is stored under a hash of (model, system, user)
   before it is used. A run that crashes halfway resumes without re-asking the model for finished
   chunks, and gets the same answers, so recovery cannot change the result.

Clients add a fourth, transport level: ``invocation_id_for`` derives the Agent Bricks invocation id
from the content key, so a retried POST is de-duplicated by the runtime before the agent runs.

``Ledger`` is a protocol; ``MemoryLedger`` is for tests and local runs, the Lakebase implementation
lives with the deployed agent.
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from osfi_mrm.frameworks.contract import (
    FRAMEWORK_CONTRACT,
    ContractError,
    active_control_ids,
    validate_framework,
)
from osfi_mrm.frameworks.parse import (
    MAX_CHUNK_WORDS,
    RESPONSE_SCHEMA,
    ChunkCallError,
    Headings,
    Pages,
    parse_framework,
    system_prompt,
)

# Version of the code that turns model answers into a map (grounding, merging, validation).
# Bump it when that logic changes: every content key changes, so maps are rebuilt, while model
# calls (keyed by prompt, not by engine) are reused from the ledger, so the rebuild is free.
ENGINE_VERSION = 3

# Namespace for invocation ids derived from content keys (stable across releases).
INVOCATION_NAMESPACE = uuid.UUID("6b1f3c2e-5f4a-4f0b-9b8e-2d7a0c1e9f31")

LEDGER_SCHEMA = "osfi_mrm"
LEDGER_DDL = (
    f"CREATE SCHEMA IF NOT EXISTS {LEDGER_SCHEMA}",
    f"""CREATE TABLE IF NOT EXISTS {LEDGER_SCHEMA}.model_calls (
    call_key text PRIMARY KEY,
    model text NOT NULL,
    response text NOT NULL,
    invocation_id text,
    created_at timestamptz NOT NULL DEFAULT now())""",
    f"""CREATE TABLE IF NOT EXISTS {LEDGER_SCHEMA}.parse_results (
    content_key text PRIMARY KEY,
    framework_id text NOT NULL,
    document text NOT NULL,
    result jsonb NOT NULL,
    notes jsonb NOT NULL,
    invocation_id text,
    created_at timestamptz NOT NULL DEFAULT now())""",
    # Append-only audit of every attempt, so the demo can show retries converging.
    f"""CREATE TABLE IF NOT EXISTS {LEDGER_SCHEMA}.parse_attempts (
    id bigserial PRIMARY KEY,
    content_key text NOT NULL,
    invocation_id text,
    attempt int,
    outcome text NOT NULL,
    model_calls_made int NOT NULL,
    model_calls_reused int NOT NULL,
    at timestamptz NOT NULL DEFAULT now())""",
)


def _sha(obj) -> str:
    data = obj if isinstance(obj, str) else json.dumps(obj, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def content_key(filename: str, pages: Pages, headings: Headings | None, controls: list[dict],
                model: str, max_chunk_words: int = MAX_CHUNK_WORDS) -> str:
    """Hash of every input that determines a parse result."""
    document = {"filename": filename, "pages": [[int(n), t] for n, t in pages],
                "headings": {str(k): v for k, v in sorted((headings or {}).items())}}
    return _sha({
        "contract": FRAMEWORK_CONTRACT,
        "engine": ENGINE_VERSION,
        "catalog": _sha(sorted(controls, key=lambda c: c["id"])),
        "prompt": _sha(system_prompt()),
        "schema": _sha(RESPONSE_SCHEMA),
        "model": model,
        "max_chunk_words": max_chunk_words,
        "document": _sha(document),
    })


def invocation_id_for(key: str, retry: int = 0) -> str:
    """Deterministic Agent Bricks invocation id for a content key and retry number.

    The runtime keeps a failed invocation failed under its id, so a retry needs a new id. Making
    retry *n*'s id a function of (key, n) keeps retries de-duplicated too: two clients retrying
    the same document reach the same invocations.
    """
    return str(uuid.uuid5(INVOCATION_NAMESPACE, key if retry == 0 else f"{key}#retry{retry}"))


def call_key(model: str, system: str, user: str) -> str:
    return _sha({"model": model, "system": system, "user": user})


class Ledger(Protocol):
    """Durable, first-writer-wins storage. ``put_*`` return what is stored after the write."""

    def get_result(self, key: str) -> dict | None: ...
    def put_result(self, key: str, framework_id: str, document: str, result: dict,
                   notes: list[str], invocation_id: str | None) -> dict: ...
    def get_call(self, key: str) -> str | None: ...
    def put_call(self, key: str, model: str, response: str, invocation_id: str | None) -> str: ...
    def log_attempt(self, key: str, invocation_id: str | None, attempt: int | None, outcome: str,
                    made: int, reused: int) -> None: ...


@dataclass
class MemoryLedger:
    """In-process ``Ledger`` with the same first-writer-wins semantics, for tests and dev."""

    results: dict[str, dict] = field(default_factory=dict)
    calls: dict[str, str] = field(default_factory=dict)
    attempts: list[dict] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def get_result(self, key):
        return self.results.get(key)

    def put_result(self, key, framework_id, document, result, notes, invocation_id):
        with self._lock:
            return self.results.setdefault(key, {"result": result, "notes": notes,
                                                 "framework_id": framework_id})

    def get_call(self, key):
        return self.calls.get(key)

    def put_call(self, key, model, response, invocation_id):
        with self._lock:
            return self.calls.setdefault(key, response)

    def log_attempt(self, key, invocation_id, attempt, outcome, made, reused):
        self.attempts.append({"content_key": key, "invocation_id": invocation_id,
                              "attempt": attempt, "outcome": outcome, "made": made,
                              "reused": reused, "at": datetime.now(UTC).isoformat()})


def parse_idempotent(
    filename: str,
    pages: Pages,
    headings: Headings | None,
    controls: list[dict],
    call_model: Callable[[str, str], str],
    model: str,
    ledger: Ledger,
    *,
    invocation_id: str | None = None,
    attempt: int | None = None,
    max_workers: int = 4,
    max_chunk_words: int = MAX_CHUNK_WORDS,
) -> dict:
    """Return the framework map for these inputs, computing it at most once.

    Returns ``{"content_key", "framework_id", "document", "notes", "cached", "model_calls"}``.
    A failed model call raises ``ChunkCallError``; the calls that succeeded are already stored,
    so a retry resumes from them. Only a map that passes ``validate_framework`` is stored; an
    invalid result raises ``ContractError`` and stays reproducible until an input changes.
    """
    key = content_key(filename, pages, headings, controls, model, max_chunk_words)
    stored = ledger.get_result(key)
    if stored is not None:
        ledger.log_attempt(key, invocation_id, attempt, "cached", 0, 0)
        return _response(key, stored, cached=True, made=0, reused=0)

    counts = {"made": 0, "reused": 0}
    lock = threading.Lock()

    def complete(system: str, user: str) -> str:
        ck = call_key(model, system, user)
        hit = ledger.get_call(ck)
        if hit is not None:
            with lock:
                counts["reused"] += 1
            return hit
        response = call_model(system, user)
        with lock:
            counts["made"] += 1
        return ledger.put_call(ck, model, response, invocation_id)

    try:
        doc, notes = parse_framework(filename, pages, controls, complete,
                                     generated_by=f"agent:{model}", headings=headings,
                                     max_workers=max_workers, max_chunk_words=max_chunk_words,
                                     strict=True)
    except ChunkCallError:
        ledger.log_attempt(key, invocation_id, attempt, "failed", counts["made"],
                           counts["reused"])
        raise
    try:
        validate_framework(doc, active_control_ids(controls))
    except ContractError:
        ledger.log_attempt(key, invocation_id, attempt, "invalid", counts["made"],
                           counts["reused"])
        raise
    stored = ledger.put_result(key, doc["framework_id"], filename, doc, notes, invocation_id)
    raced = stored["result"] != doc  # a concurrent duplicate stored first; return its map
    ledger.log_attempt(key, invocation_id, attempt, "raced" if raced else "computed",
                       counts["made"], counts["reused"])
    return _response(key, stored, cached=raced, **counts)


def _response(key: str, stored: dict, *, cached: bool, made: int, reused: int) -> dict:
    return {"content_key": key, "framework_id": stored["framework_id"],
            "document": stored["result"], "notes": stored["notes"], "cached": cached,
            "model_calls": {"made": made, "reused": reused}}

"""Guideline-agnostic evidence rules.

* ``evidence`` — the fields a rule may test (the shared vocabulary).
* ``dsl`` — the data-only condition language and its validator.
* ``pack`` — rule packs (one YAML file per guideline in ``packs/``): load, validate, evaluate.
* ``candidates`` — the agent-to-rule path: an LLM reads a guideline section and proposes rules in
  the same language; they are validated, dry-run against the registry, and promoted by a person.
"""

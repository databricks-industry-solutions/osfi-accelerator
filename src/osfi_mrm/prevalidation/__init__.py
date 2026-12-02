"""Agentic pre-validation of a model against a supervisory guideline.

* ``submission`` — assemble what the agent assesses: registry evidence plus the developer's
  documentation (descriptions, tags, run parameters and metrics, notebook markdown).
* ``domains`` — the MRM domains, verdicts and prompts.
* ``engine`` — planner, parallel domain specialists, grounding checks and the summary editor.
* ``run`` — load the guideline and the registry, run the engine per model, and write
  ``prevalidation_runs`` and ``prevalidation_findings``.

The result is advisory. Deterministic findings still come only from the rule packs.
"""

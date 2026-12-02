"""The pre-validation agent: pure Python, no Flask and no Spark.

Shared by the app (on-demand runs, streamed to the browser) and the pre-validate job (estate-wide
runs written to the registry), so both use exactly the same planner, prompts and grounding.

* ``submission`` — build what the agent assesses from registry rows (evidence + documentation).
* ``domains`` — MRM domains, verdicts and prompts.
* ``engine`` — planner, parallel domain specialists, grounding checks and the summary editor.
"""

# Genie Code skills

Skills for **Genie Code**, the assistant in Databricks notebooks. Model developers use them while
they build a model:

| Skill | What it does |
|---|---|
| [`mrm-notebook-scaffold`](skills/mrm-notebook-scaffold/SKILL.md) | Scaffolds a model-documentation notebook for a loaded guideline and a model objective. Each section is cited to the guideline's own text, and the code logs exactly what the registry harvests. |
| [`mrm-model-gaps`](skills/mrm-model-gaps/SKILL.md) | For the model you are building, reads its rule findings, pre-validation verdicts and harvested documentation, and proposes the specific description, tag or logging call that would close each one |

The skills are plain Markdown, so customers can copy and edit them: change the document outline,
the house style, or the tags an institution requires.

## One-time setup

1. **Put the skills in the workspace.** Deploy the bundle or clone this repository into a Git
   folder. The skills then live at
   `/Workspace/Users/<you>/.bundle/osfi-mrm/<target>/files/genie-code/skills` (bundle) or
   `/Workspace/Users/<you>/<repo>/genie-code/skills` (Git folder).
2. **Add the skills folder.** In Genie Code, open **Customizations → Skills → Extra skill folders**
   and add that path. `mrm-notebook-scaffold` and `mrm-model-gaps` then appear in the skills list.
3. **Add the guideline functions.** Under **Customizations → Connectors → Add MCP Servers → Unity
   Catalog Function**, add these functions from `<catalog>.<registry_schema>`:
   - `list_guidelines`
   - `get_guideline_sections`
   - `get_guideline_section`

   Add `list_guidelines` as well as the two getters. Without it the skill cannot tell which
   guidelines are loaded, and it must never guess a guideline name. The functions are created by
   the **load guidelines** job; see [../docs/agentic-evaluation.md](../docs/agentic-evaluation.md).
4. **Make the registry readable.** `mrm-model-gaps` reads `gap_findings`, `prevalidation_latest`
   and `model_documentation` with SQL. You need `SELECT` on the registry schema.

## Using them

- *"Scaffold an MRM documentation notebook for a HIGH-materiality retail credit PD model, under
  the current OSFI guideline."* The skill lists the loaded guidelines, confirms the exact name with
  you, reads the sections, and writes the notebook.
- *"What would close the gaps on finance.risk_models.pd_classifier?"* The skill reads the
  registry and proposes concrete changes. It never invents evidence.

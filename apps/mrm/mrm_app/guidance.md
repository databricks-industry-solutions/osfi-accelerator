# Evidence pack guidance

One section per part of the model evidence pack. Each heading is `## <section_id> | <Header>`;
the paragraphs under it explain what the section should contain and how to fill it when it is
empty. The app shows this text under each section heading and in its empty state. Edit this file
to adapt the guidance to your institution's model documentation standard.

## summary | Executive summary

The registered model's description, written by the model owner. It should state the business
problem, the decisions the model informs, who uses it, and what could go wrong for the institution
or its customers if it is wrong. Reviewers use it to judge materiality and the review intensity
the guideline's requirements call for.

To fill it, set the description on the registered model in Catalog Explorer, or with
`MlflowClient().update_registered_model(name, description=...)`.

## evaluations | Performance evaluation runs

Immutable assessment events for the exact registered artifact version or model-service revision.
Each event identifies its MLflow run, dataset and digest, metrics, acceptance thresholds, result
artifacts, evaluator method, outcome and recording identity. Earlier versions remain available
for comparison. Evaluation results support independent review and never grant approval.

Run the class-specific evaluation example and call `osfi_mrm.evaluations.record_evaluation` with
its actual run and result artifacts. Refreshing inventory does not erase evaluation history.
Framework documentation pre-validation appears separately because it answers a different question.

## history | Model history

Every registered version of the model, who registered it and when, and the aliases (for example
`champion`) that point to each version. This is the change record a reviewer reads to see what was
promoted and when.

Versions appear here as soon as they are registered to Unity Catalog. Use an alias for the version
in production so that the promoted version is explicit.

## submission | Model submission

The description of the version under review: what changed from the previous version, why, and the
expected effect. A new version is a model change, and the guideline usually expects changes to be
justified and reviewed in proportion to their risk.

To fill it, set the description on the model version in Catalog Explorer, or with
`MlflowClient().update_model_version(name, version, description=...)`.

## development | Developmental history and conceptual soundness

The training run's description: the approach taken, why these libraries, features and data were
chosen, and the assumptions, constraints, dependencies, limitations and risks known at the start.
Using evidence from the run, it should explain why this candidate was selected and why the
alternatives were discarded, and, where relevant, how fairness and explainability were addressed.

To fill it, add a description to the MLflow run (the run's Description field, or
`mlflow.set_tag("mlflow.note.content", ...)` inside the run).

## notebook | Developmental overview

The notebook that trained the model, as the developer documented it: markdown sections from data
sourcing and preparation, through exploratory analysis, feature and model selection, to testing and
explainability, with the outputs that support each step. A notebook built from an institution-wide
documentation template keeps this consistent across models.

This is read from the notebook behind the training run. Runs started by a job include cell outputs;
interactive runs include the cells only. Structure the notebook with markdown headings; the Genie
Code skills shipped with the accelerator can scaffold one against a loaded guideline.

## artifacts | Artifacts

What was logged with the model: its flavors (the frameworks and versions needed to load it) and
the files stored with the run. Together they show what is needed to reproduce and deploy the model.

Log the model with `mlflow.<flavor>.log_model(...)` (or `mlflow.pyfunc.log_model`) so its flavors
and environment are recorded.

## parameters | Parameters

The parameters and hyperparameters logged for the training run. They let a reviewer reproduce the
run and check that the chosen settings match what the documentation describes.

Log them with `mlflow.log_params(...)`, or enable MLflow autologging.

## metrics | Metrics

The evaluation metrics logged for the run, such as accuracy, AUC, calibration or error measures.
They are the measured performance that the documentation's claims and the monitoring thresholds
should refer to.

Log them with `mlflow.log_metrics(...)`, `mlflow.evaluate(...)` or autologging.

## signature | Signature

The model's input and output schema: the features it expects and the predictions it returns. It
defines the contract that serving and monitoring rely on.

Log a signature with the model (`signature=infer_signature(X, y_pred)` or an `input_example`).

## data | Data dependencies

The datasets the training run read, with their source and version, so the training data can be
identified, checked for quality and representativeness, and reproduced.

Record them with `mlflow.log_input(mlflow.data.from_spark(df, table_name=...), context="training")`.
Training on Unity Catalog tables also gives table-level lineage.

## lineage | Lineage

Where the model's inputs come from and what it depends on: training tables (logged by MLflow) and
upstream models, serving endpoints and functions (declared through the model's resources or tags).
Model-of-models dependencies are part of the inventory the guideline expects.

Log inputs with `mlflow.log_input`; declare upstream models with the `mrm_upstream_models` tag.

## inventory | Inventory

The identity of the model as the registry tracks it: name, version, champion version, type, owner,
serving endpoint, inference table and monitored tables, and the governed tags (risk tier,
materiality, complexity, review status).

These are harvested automatically. Set the owner in Unity Catalog and the governed `mrm_*` tags on
the registered model.

## findings | Rule findings

The deterministic evidence checks from the rule packs. Each finding names the rule, the guideline
requirement it evidences, and its severity. A finding disappears on the next refresh once the
evidence exists.

## controls | Controls and attestations

This model's evidence per universal control. A control is checked automatically when an active
rule names it, and is in gap while one of those rules fails. A documentary control (no rule) stays
pending until a reviewer attests it: met (with an evidence link), not met, or not applicable. One
attestation counts for every framework that maps a requirement to the control, so the same
evidence answers every loaded framework.

Attestations are appended to `control_attestations` by the app, with you as `attested_by`. The
model owner and developer cannot attest their own model.

## monitoring | Monitoring

Liveness of the data-quality monitors attributed to the model, and the GenAI evaluation scores for
agents. Monitoring evidence shows that the model is watched for drift and degradation after
deployment.

Attach a monitor to the model's inference table, or list monitored tables in the
`mrm_monitored_tables` tag.

## signoff | Sign-off

The decisions recorded for this model by its owner, reviewer and approver: approve, approve with
conditions, or reject, with the conditions, approved uses, limitations and next review date.

Reviewers and approvers record decisions below (**Record a decision**). Each one is appended to
`signoff_decisions` by the app, with you as `decided_by` and the open findings at that moment.

## prevalidation | Agentic pre-validation

An agent reads the chosen guideline section by section and judges this model's documentation and
evidence requirement by requirement: ready, strengthen, missing, over-indexed, deferred or not
applicable. Every verdict is checked against the passage it cites; open a citation to see the
highlighted page. This is a developer-stage advisory, not a validation, and it raises no findings.

Choose a guideline and run it here, or run the pre-validate job to store results for every model.

# Three model classes, one governance lifecycle

Every class follows **identify → evaluate → publish evidence → request review → review → approve → serve/use → monitor**.
The MRM registry links each evaluation and decision to a fixed model version or configuration
revision. A passing evaluation supplies evidence; independent people still decide suitability.
The owner or developer must first submit **Request review** for the exact harvested revision;
the verified requester is stored in `signoff_submissions` and cannot review or approve it.
Deployment/use also requires a canonical pack published to the configured `evidence_packs`
source and a matching hash on the latest approver decision. Core refresh only reads packs.
The explicit sample publisher builds synthetic evaluation-only canonical JSON artifacts in
MLflow for allowlisted `pd_lifecycle`, `custom_llm` and `service_lifecycle` models in the managed
samples schema. It requires the unchanged default managed `evidence_packs` placeholder's
comment/type and normal write permission; it refuses external sources. Institutional models
need a trusted external publisher and a configured `evidence_packs` source with appropriate
validation evidence. Publication never grants approval. Passing evaluations, printable pages
and approval rows without matching hashes leave `is_approved()` false. New pack content stales
an existing approval and requires renewed review and approval.

| Class | Governed identity | Serving target | Reproducibility record |
|---|---|---|---|
| `mlflow_ml` | UC registered model and numbered version | Custom Model Serving endpoint | MLflow artifact, training run, datasets, code and parameters |
| `custom_llm` | UC registered model and numbered version | Custom Model Serving endpoint loading its own weights | Pinned source commit, fine-tuning run, saved weights/tokenizer, logged model code |
| `model_service` | Metadata-only UC model anchor and explicit configuration revision | Three-part Unity Gateway model-service name | Reviewed service configuration snapshot, provider/destination revision, evaluation run |

The service anchor represents an institution's governed use of a provider or Databricks model.
It does not create another model service, copy provider weights or confer service access.
Provider-backed and Databricks-hosted model services use the same class. A model service that
routes to a model provider service continues to call through the model service's policy and
permissions. Direct provider passthrough requires its own integration.

The registry's `evaluation_runs` stores model class, exact revision, accountable owner, serving
target, MLflow run reference, dataset URI/digest, metrics, threshold policy, artifacts, outcome,
evaluator and recording actor/time. The app shows evaluation history in the model evidence pack.
Refresh and retirement preserve these records. Lakebase sync publishes them to the operational
app; new evaluations therefore need a sync before they appear there.

## Prepare once

Follow the [single-model walkthrough](model-lifecycle.md) to deploy the bundle and run `mrm_setup`.
Choose the CLI profile, catalog, samples schema and accountable owner explicitly. Each command
below uses the same bundle variables and profile. The `sample_models` showcase stays
optional (`osfi_mrm_install` does not run it); it does not replace the approval-gated examples.

On an existing installation, rerun `mrm_setup` to create the append-only evaluation table and
apply its retention property, then synchronize Lakebase. Ordinary inventory refreshes leave
evaluation records unchanged. Grant evaluation writers UC `MODIFY` under the institution's
access policy; Delta append-only protection rejects updates and deletes. Lakebase viewers need
only `SELECT` on evaluation history. The app records approval decisions separately.

The optional `mrm_model_classes` job installs PyTorch, Transformers, Accelerate and OpenAI into
its Databricks environment. Choose a small CPU-compatible causal LM and a full source commit;
large models need a separate training and GPU serving configuration. No training runs locally.
The job logs exact installed model-runtime package versions into the MLflow artifact.

## MLflow machine learning model

Use the `pd_lifecycle` classifier from the [walkthrough](model-lifecycle.md):

```bash
databricks bundle run mrm_model_lifecycle --params lifecycle_step=train --profile <profile> --var catalog=<catalog>
databricks bundle run mrm_refresh --profile <profile> --var catalog=<catalog>
```

Training records discrimination, calibration, stability and illustrative fairness evaluation
evidence. Inspect the exact numbered candidate version and its evaluations in the app. Complete
the walkthrough's explicit `lifecycle_step=publish-evidence,model_version=<version>` step,
refresh/sync, request review and complete independent approval. Export Lakebase decisions when
enabled, then run the `serve`
and `monitor` steps with that version. Retraining produces a new candidate and new evidence.

## Custom LLM on custom Model Serving

The example in [notebook 14](../notebooks/14_model_classes.py) actually fine-tunes selected causal
LM weights on three synthetic credit-risk explanations for five CPU steps. It saves those
weights and the tokenizer, and logs an MLflow models-from-code artifact. At inference time,
`LocalLanguageModel` loads only the logged local artifacts; it makes no provider API call.
The tiny corpus and training budget illustrate the mechanics and do not establish useful
credit-advice capability.

1. Select a licensed, small causal model and its full immutable Hugging Face commit. Run:

   ```bash
   databricks bundle run mrm_model_classes --params model_class=custom_llm,class_step=register,model_owner=<principal>,source_model=<organization/model>,source_revision=<full_commit> --profile <profile> --var catalog=<catalog>
   ```

   The job prints `<catalog>.mrm_samples.custom_llm` and its new version. Registration leaves
   the version under the `candidate` alias and starts no endpoint.

2. Evaluate that exact candidate:

   ```bash
   databricks bundle run mrm_model_classes --params model_class=custom_llm,class_step=evaluate,model_owner=<principal>,model_version=<version> --profile <profile> --var catalog=<catalog>
   databricks bundle run mrm_refresh --profile <profile> --var catalog=<catalog>
   ```

   Synchronize Lakebase when enabled. Inspect evaluation metrics, prediction artifacts,
   limitations and findings in the app. Failed keyword checks remain visible as `fail`.

3. Publish the exact candidate's evaluation pack before **Request review**:

   ```bash
   databricks bundle run mrm_model_classes --params model_class=custom_llm,class_step=publish-evidence,model_owner=<principal>,model_version=<version> --profile <profile> --var catalog=<catalog>
   databricks bundle run mrm_refresh --profile <profile> --var catalog=<catalog>
   ```

   Synchronize Lakebase when enabled, request review as the owner/developer, then complete
   independent review and approval. In Lakebase mode, synchronize
   decisions back to UC so the deployment gate sees them. Serve and monitor:

   ```bash
   databricks bundle run mrm_model_classes --params model_class=custom_llm,class_step=serve,model_owner=<principal>,model_version=<version> --profile <profile> --var catalog=<catalog>
   databricks bundle run mrm_model_classes --params model_class=custom_llm,class_step=monitor,model_owner=<principal>,model_version=<version> --profile <profile> --var catalog=<catalog>
   ```

   Serving checks approval before endpoint changes, deploys the numbered artifact and sets its
   champion alias. Monitoring refuses an endpoint that serves another version or still has a
   configuration update in progress. It records a fresh performance evaluation against the
   live endpoint, including latency, then preserves that run alongside previous results.

The endpoint uses `Small` CPU serving and a separate inference-log prefix. Choose another
deployment configuration for models that exceed that capacity. Refresh the registry and sync
Lakebase after serving/monitoring to publish current evidence.

## Provider or Databricks model service

Choose an existing model service and obtain its exact three-part name and configuration through
the Unity Gateway UI or CLI. The caller needs `USE CATALOG`, `USE SCHEMA` and `EXECUTE` on that
service; Model Serving endpoint permissions do not grant model-service access.

Inspect installed CLI help, then export the selected service:

```bash
databricks ai-gateway get-model-service --help
databricks ai-gateway get-model-service 'model-services/<catalog>.<schema>.<service>' --profile <profile> --output json > service-config.json
```

Capture routing, destination/provider model identifiers, policies, prompt/application revision
and ownership in the review evidence. If provider weights have no immutable public version,
record that limitation and adopt a change-notification/re-evaluation policy. The service
configuration digest identifies the observed configuration; it cannot pin provider weights.

Compute the canonical JSON revision and upload the snapshot to a selected UC Volume:

```bash
python -c 'import hashlib,json; print(hashlib.sha256(json.dumps(json.load(open("service-config.json")),sort_keys=True).encode()).hexdigest())'
databricks fs cp service-config.json 'dbfs:/Volumes/<catalog>/<schema>/<volume>/service-config.json' --profile <profile>
```

Use the printed digest as `<revision>`. The notebook checks the snapshot's service name and
digest before each operation. Refresh this snapshot before a production-use gate and compare it
with the approved revision. The example does not continuously watch upstream configuration;
restrict service `MANAGE` permissions and re-register/review every changed configuration.

```bash
databricks bundle run mrm_model_classes --params model_class=model_service,class_step=register,model_owner=<principal>,model_service=<service_name>,service_revision=<revision>,service_config_path=/Volumes/<catalog>/<schema>/<volume>/service-config.json --profile <profile> --var catalog=<catalog>
databricks bundle run mrm_model_classes --params model_class=model_service,class_step=evaluate,model_owner=<principal>,model_service=<service_name>,service_revision=<revision>,service_config_path=/Volumes/<catalog>/<schema>/<volume>/service-config.json --profile <profile> --var catalog=<catalog>
databricks bundle run mrm_refresh --profile <profile> --var catalog=<catalog>
```

The first command creates the in-scope metadata anchor
`<catalog>.mrm_samples.service_lifecycle`. The second runs validation with the job identity's
restricted service access. Inference uses the OpenAI Responses client at
`/ai-gateway/mlflow/v1/responses`, with the three-part service name in `model`. Databricks handles
provider credentials. No custom endpoint or local weight artifact participates.

Inspect the service snapshot, benchmark and limitations. Publish the evaluation pack for that
same configuration digest before requesting review:

```bash
databricks bundle run mrm_model_classes --params model_class=model_service,class_step=publish-evidence,model_owner=<principal>,model_service=<service_name>,service_revision=<revision>,service_config_path=/Volumes/<catalog>/<schema>/<volume>/service-config.json --profile <profile> --var catalog=<catalog>
databricks bundle run mrm_refresh --profile <profile> --var catalog=<catalog>
```

Synchronize Lakebase when enabled, choose **Request review** as the owner/developer and complete
independent review and approval for the revision. Export Lakebase decisions. Run the same command with
`class_step=use` to check exact-revision approval before calling the service, or
`class_step=monitor` to record a fresh assessment. Production applications must enforce the
same approval gate and service access policy; registering the anchor does not intercept other
applications' traffic. For a revised configuration, rerun `class_step=register` with the new
snapshot and digest. `register_service_model` updates only an existing anchor for that same
service and refuses an unrelated registered model. Refresh, evaluate and obtain new decisions
for the changed revision; earlier evaluations and decisions remain in their history tables.

## Evaluation standards and continuing monitoring

The language-model examples share a three-question synthetic dataset. Both record keyword
accuracy, nonempty response rate and mean latency. The declared demonstration threshold is
keyword accuracy of at least two thirds and a nonempty rate of one. MLflow retains the dataset,
predictions, service configuration when applicable, metrics and outcome; MRM retains their
immutable run references and dataset digest.

These keyword checks demonstrate comparable recorded evaluations. Human semantic correctness,
fairness, grounding, privacy, safety, robustness and workload-specific thresholds require
additional evaluation datasets/scorers and independent judgment. Record those evaluations with
the same `record_evaluation` API. Evaluation errors produce an `error` event and fail the job;
they never produce an approval or successful score.

Repeat evaluations against production-like data and compare run histories. Configure endpoint
inference logs or model-service inference tables and operational alerts under the institution's
retention policy. The custom ML walkthrough also demonstrates label-aware drift/performance
monitoring. Schedule refresh and Lakebase synchronization so the app reflects new evidence.
Data, artifact, prompt, provider-routing or risk changes trigger a fresh evaluation and review.

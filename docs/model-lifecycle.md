# Walk one model through its lifecycle

This walkthrough starts with one synthetic credit-risk classifier, `pd_lifecycle`, and follows
the same version through development, evaluation, independent review, approval, serving and
performance monitoring. The app's **Walkthrough** explains the stages; the commands below
execute them. All training data is synthetic.

| Stage | Action | Evidence to inspect |
|---|---|---|
| Develop | Train and register a candidate | MLflow run, parameters, dataset lineage, signature and UC version |
| Evaluate | Inspect holdout testing and limitations | AUC, KS, calibration, stability and fairness metrics; model documentation |
| Publish pack | Explicit sample publisher hashes synthetic evaluation evidence | Canonical JSON artifact, hash and `evidence_packs` row |
| Submit | Owner or developer requests review of the exact harvested version | Trusted requester in `signoff_submissions` |
| Review | Independent reviewer records a recommendation | Reviewer identity, rationale, conditions and evidence snapshot |
| Approve | Separate approver decides on the exact version | Approved uses, affirmed risk rating, residual risk and next review date |
| Serve | Run the approval gate and deploy that version | Model Serving configuration, version and inference logging |
| Monitor | Score a portfolio, create monitoring and refresh | Scored table, monitoring configuration, metrics and review triggers |

The MRM registry collects evidence and records decisions. It does not train or deploy models
during a refresh. The separate `mrm_model_lifecycle` example job performs those actions when
explicitly run. OSFI E-23 supplies the initial rule pack and tier policy; the stages apply
under other frameworks too.

## 1. Set up the registry

Choose a Databricks CLI profile and a Unity Catalog catalog. The workspace needs serverless
compute, a SQL warehouse, and permission to create the accelerator schemas. See the
[prerequisites](../README.md#prerequisites). Pass the same catalog, schema and warehouse
overrides on every command.

```bash
databricks bundle deploy --profile <profile> --var catalog=<catalog>
databricks bundle run mrm_setup --profile <profile> --var catalog=<catalog>
databricks bundle summary --profile <profile> --var catalog=<catalog>
```

The setup job creates the registry, an accelerator-owned samples schema, the app grants and a
Genie space. Open the app URL from the bundle summary. The default samples schema is
`mrm_samples`; the model name will be `<catalog>.mrm_samples.pd_lifecycle`.

For a responsive operational app with transactional data entry, configure
[Lakebase](lakebase.md). Choose the database and caller permissions explicitly. Warehouse mode
remains available while migrating.

The optional `sample_models` job populates four showcase workloads, including endpoints that
the sample code serves before MRM approval; `osfi_mrm_install` does not run it. Run `mrm_setup`
alone for this approval-before-serving walkthrough.

## 2. Train, evaluate and register a candidate

```bash
databricks bundle run mrm_model_lifecycle --params lifecycle_step=train --profile <profile> --var catalog=<catalog>
```

The training step creates synthetic credit data, splits it into training and holdout sets,
trains an XGBoost classifier, computes holdout metrics and logs the model in MLflow. It registers
`pd_lifecycle` in Unity Catalog and prints the new version. Keep that version number for every
later step. Registration alone does not grant approval or start a serving endpoint.

The training step assigns the `candidate` alias. Discovery and harvesting inspect `candidate`
when present, then `champion`, then the latest numeric version when neither alias exists.
The inventory keeps the champion version separately, so a new candidate can enter review while
an older champion continues serving. Moving `candidate` changes the version under review;
it never grants approval or changes serving traffic.

Open the MLflow run and UC model version. Inspect the parameters, metrics, input example,
signature, dataset lineage and model descriptions. Evaluate AUC and KS for discrimination,
Brier score and observed versus predicted default rates for calibration, and PSI for stability.
Read the assumptions, fairness limitations and intended use alongside the scores. Synthetic
holdout performance provides demonstration evidence; real deployment requires an institution's
own datasets and acceptance standards.

Training computes evaluation metrics before registration so the registered candidate carries
its test evidence. Reviewers evaluate that candidate's suitability independently in the next
stages. An advisory framework pre-validation run assesses documentation completeness; it does
not replace model performance evaluation or an independent reviewer.

## 3. Publish the sample evidence pack and refresh the registry

Use the numeric version printed by training:

```bash
databricks bundle run mrm_model_lifecycle --params lifecycle_step=publish-evidence,model_version=<version> --profile <profile> --var catalog=<catalog>
databricks bundle run mrm_refresh --profile <profile> --var catalog=<catalog>
```

The explicit publisher in `samples/credit_pd/evidence_publisher.py` builds a demonstration-only
canonical JSON pack from evaluations for the exact revision, logs its hashed artifact in MLflow,
and appends the hash, format and artifact URI to the default `evidence_packs` placeholder.
It is restricted to allowlisted lifecycle samples in the accelerator-managed samples schema,
requires the unchanged managed placeholder's comment/type and normal write permissions, and
refuses an external pack source. It neither creates an approval nor replaces institutional
validation. Refresh itself only reads pack evidence; it does not publish packs.

In Lakebase mode, run the [synchronization command](lakebase.md#migrate-and-deploy) after refresh
to publish harvested evidence to the app. Refresh discovers models in scope, harvests their
MLflow and UC evidence, runs the active framework rules, and measures risk appetite.

Open **Overview**, choose `pd_lifecycle`, and verify the exact version. The evidence pack should
show documentation, run metrics, lineage and findings. Sign-off starts as `pending`. Endpoint
and monitoring evidence remain incomplete until their later stages. Review those findings in
context; they describe missing evidence and do not all represent failed performance tests.

## 4. Record independent review and approval

The model developer, reviewer and approver use separate identities. Grant only the appropriate
review and approval roles access to decision entry. The tier policy can also restrict those
roles to account groups. See [sign-off](signoff.md) for fields and enforcement.

1. The owner or developer chooses **Request review** on the Model page (or calls
   `POST /api/signoff/submissions`) for the exact harvested version. The app records the verified
   requester in `signoff_submissions`; a decision without this request is refused.
2. The reviewer opens the candidate's evidence pack, assesses conceptual soundness, performance,
   limitations and findings, then chooses **Record a decision** with role **Reviewer**. Record
   `approve`, `condition` or `reject`, with a rationale and any compensating mitigants.
3. A different approver reviews that recommendation and records a decision with role
   **Approver** for the same version. An approval needs approved uses, the risk rating, residual
   risk and a next review date. Conditional use also needs mitigants or justification.
4. Confirm the model's sign-off state and decision history. A rejection blocks serving. A
   conditional approval carries its documented conditions; the deployment operator must ensure
   those conditions permit the intended deployment.

The app verifies the proxy actor header against the forwarded-token identity, runs checks as
that user, and writes audit records through its service principal. It prevents developers and owners from reviewing or approving their own model, and
prevents the submitter from reviewing or approving and the reviewer from approving that version. A new version needs its own decisions.

With Lakebase enabled, synchronize decisions back to Unity Catalog before serving. The app's
live sign-off status updates immediately, while the UC deployment gate sees decisions after
sync completes. Verify the export succeeds; a pending UC state blocks the serving step.

A passing evaluation, sample publication or an approval row alone does not permit deployment.
The latest approver decision must carry the current canonical pack hash; missing packs or
either missing hash make `is_approved()` false. The printable app page is not itself that pack.
For institutional models, configure `evidence_packs` to a trusted external publisher's source
and apply the institution's evidence standards; the restricted demo publisher never writes it.
Republishing changed pack content makes an existing approval stale and requires renewed review
and approval of the new hash. Publishing identical content does not manufacture a decision.

## 5. Serve the approved version

Replace `<version>` with the version from training and approval:

```bash
databricks bundle run mrm_model_lifecycle --params lifecycle_step=serve,model_version=<version> --profile <profile> --var catalog=<catalog>
```

The step calls the registry's `is_approved(model_key, version)` gate before changing serving
resources. Pending, rejected, overdue or otherwise invalid approvals stop execution. The step
deploys that exact version, then updates its champion alias. An alias alone never serves a
model and never grants MRM approval.

Model Serving can take several minutes to provision. After the job succeeds, inspect the
endpoint's served model name and version and the configured inference logging. Run
`mrm_refresh` again, followed by Lakebase sync when enabled, to display deployment evidence in
the app. The gate checks approval at deployment time; runtime monitoring and the institution's
deployment permissions remain separate controls.

## 6. Monitor performance and repeat the review cycle

```bash
databricks bundle run mrm_model_lifecycle --params lifecycle_step=monitor,model_version=<version> --profile <profile> --var catalog=<catalog>
databricks bundle run mrm_refresh --profile <profile> --var catalog=<catalog>
```

The monitoring step scores the synthetic portfolio with the chosen registered version and
creates label-aware monitoring. Inspect the scored Delta table and monitoring outputs, then
open **Monitoring** in the model's evidence pack. In Lakebase mode, synchronize after refresh.
Monitor provisioning and metric calculation can finish later; wait for the monitor refresh
and rerun MRM refresh when outputs become available. Monitor quota failures appear as warnings
and leave a monitoring evidence gap to resolve.

Compare production performance with the development baseline and the model's acceptance
standards. Data changes, monitoring breaches, changed risk ratings and overdue review dates
can trigger another review. Schedule `mrm_refresh` and Lakebase synchronization for continuing
evidence updates; the bundle creates the refresh schedule paused.

Train again to create a new version, evaluate it, refresh its evidence, and repeat independent
review and approval before serving it. Keep historical evaluations and decisions with the
versions they assess.

## Continue with the rest of the accelerator

- [Bring your own models](bring-your-own-models.md): widen discovery scopes and map ownership.
- [Framework rule packs](rule-packs.md): map requirements to deterministic evidence checks.
- [Agentic pre-validation](agentic-evaluation.md): assess documentation against cited passages.
- [Risk appetite](risk-appetite.md): measure estate-level limits and record remediation.
- [Architecture](architecture.md): inspect the registry contracts and evidence paths.

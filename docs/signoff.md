# Model sign-off

E-23 Principle 3.4 expects an independent model review and a model approval decision. The
approval decision "typically involves two components": whether the model is suitable for its
intended use, and an affirmation of the assigned model risk rating. A model "may be approved
despite identified weaknesses or limitations provided that compensating mitigants are in place".
Appendix 1 asks the inventory to record the model reviewer, the model approver, the approved uses,
the limitations, the date of the most recent review, and the next review date.

This accelerator records the **outcome** of sign-off and checks it with rules. It does not record
the review itself. It has the data contract, the status view, a write path in the app (the Model
page's **Record a decision** form, `POST /api/signoff/decisions`), a sign-off queue, and two
proposed rules that you switch on once decisions are being recorded.

## Vocabulary

| Term | Meaning |
|---|---|
| Model owner, model reviewer, model approver | The E-23 model stakeholder roles. Decisions are recorded as `role` = `reviewer` or `approver`; the owner is the model's `owner` and records no decision |
| Security, committee | Two more deciding roles: `security` attests a served version (OSFI B-13, E-21); `committee` records appetite remediation plans and approved board packs |
| `approve` | The model is suitable for its intended use as submitted |
| `condition` | Approved with conditions or compensating mitigants (E-23: approved "despite identified weaknesses or limitations") |
| `reject` | Not approved for use |
| Evidence pack | The model's harvested evidence, findings and decision history at the time of the decision. The app's Model page prints it. A system that builds a canonical pack publishes its hash to `evidence_packs` |
| Evidence hash | sha256 of the canonical evidence pack (64 hex characters): a changed input gives a different hash |

## Data contract

The tables follow the **sign-off data contract 0.3** shared with the FINS review app
(`fins-ai-risk-signoff`), so both write the same decisions; [alignment and differences](#sign-off-data-contract-03)
are at the end of this page. `signoff_decisions` holds one row per decision. The setup job creates the table; the sign-off
workflow writes to it. The harvester never writes to it, and pruning never purges it.

| Column | Meaning |
|---|---|
| `decision_id` | Unique id of the decision |
| `model_key`, `model_version` | The model and the version decided on |
| `role` | `reviewer` or `approver` for a model; `security` for the attestation; `committee` for remediation plans and board packs |
| `decision` | `approve`, `condition` or `reject`; also `exempt` (approver, negligible-risk exemption) and `remediate` (committee) |
| `decided_by`, `decided_at` | Who recorded the decision, and when |
| `rationale` | Why |
| `conditions` | Conditions of use or compensating mitigants (for `condition`) |
| `approved_uses`, `limitations` | Appendix 1 fields |
| `risk_rating` | The risk rating that the decision affirms |
| `evidence_pack_uri` | Where the evidence pack is stored (for example, a Unity Catalog volume path) |
| `findings_snapshot` | JSON of the open `gap_findings` at decision time |
| `rule_pack_version` | The pack version that produced those findings |
| `next_review_date` | When the next review is due |
| `residual_risk` | `low`, `medium` or `high`: the residual risk assessment the approval affirms (E-23 3.4) |
| `justification` | Why the model may be used with known limitations, when there are no compensating mitigants |
| `data_fingerprint` | Hash of the lineage data tables' schemas when the decision was made (set by the app from the inventory) |
| `evidence_hash`, `evidence_format` | The version's current hash in `evidence_packs` when the decision was made, and the pack format (for example `rs.evidence.pack/1`). Null when no pack has been published |
| `submitted_by` | Who requested the review that the decision answers: the requester of the latest `signoff_submissions` row for the exact version, never a request value. They cannot decide |
| `identity_source` | How `decided_by` was established; the app writes `app_proxy_header` (see [Who can write](#who-can-write-the-decision-tables)) |
| `source_system` | Which system wrote the row: `mrm_app` for this app, for example `rs_review` for the review app |

`signoff_submissions` holds one row per review request (contract process step 1, Submit):
`submission_id`, `model_key`, `model_version`, `submitted_by`, `submitted_at`, an optional `note`,
`identity_source` and `source_system`. The app writes it when the model owner or developer
clicks **Request review**; it is append only and never purged.

`signoff_conditions` holds one row per condition of an approver's `condition` decision:
`condition_id`, `decision_id`, `description`, `owner` (accountable), `due_date`, and `met_at`,
`met_by`, `met_note`, set once when someone marks it met, with `met_op_id`, a unique id per
mark-met request that lets the app confirm its own guarded `UPDATE` landed (two overlapping
requests, even from the same person, cannot both succeed). A condition is overdue when it is unmet
after its due date. The `conditions` array on the decision keeps the descriptions for readers that
do not join.

### `evidence_packs` (read only)

`evidence_packs` holds the current pack per model version (`model_key`, `model_version`,
`evidence_hash`, `evidence_format`, `pack_json` or `evidence_pack_uri`, `built_at`), replaced on
each build by the system that builds packs. The review app publishes it as a view over its own
pack table. The accelerator only reads it: it never inserts, merges, comments, alters or drops it.

- **Source.** The bundle variable `evidence_packs` (a full `catalog.schema.name`, default
  `<catalog>.<registry_schema>.evidence_packs`) names the object that `signoff_status`, the app and
  `is_approved()` read. Point it at the publisher's table or view wherever it lives (the contract
  leaves the location open). Setup fails with a clear message if a configured source outside the
  registry schema does not exist.
- **Placeholder.** When the source is the default name and nothing of that name exists, setup
  creates an empty Delta table there, with a comment that says it is a placeholder. Standalone
  demos then work with no packs: decisions carry no hash, nothing is `stale`, and `is_approved()`
  is false until a pack is published. A publisher can replace the placeholder with its own table
  or view of the same name. Setup never touches an existing object of that name, so a table that
  an earlier setup created keeps its rows, and re-running setup changes nothing.
- **Duplicates.** Every reader takes one row per (`model_key`, `model_version`): the latest
  `built_at`. Duplicate publisher rows do not multiply status rows.
- **Teardown.** The placeholder goes with the registry schema. Teardown never drops a configured
  source outside that schema, and keeps an accelerator schema that holds one.

### `signoff_status`

The `signoff_status` view has one row per inventory model. It takes the latest **approver** row
for the harvested version, ordered by `decided_at` and then `decision_id` (a fixed tie-break),
whatever its `decision` value and whichever `source_system` wrote it. The reviewer columns use the
same order. Rows with role `security` or `committee` do not affect the state.

| State | When |
|---|---|
| `pending` | No approver row for this version |
| `approved` | Latest approver decision is `approve` |
| `conditional` | Latest approver decision is `condition` |
| `rejected` | Latest approver decision is `reject`, or any other value: `exempt`, `remediate`, an unknown string, or NULL. The rule fails closed: a later row of any other value replaces an earlier approval |
| `stale` | Latest approver decision is `approve` or `condition`, and its `evidence_hash` differs from the version's current hash in `evidence_packs` (both known) |
| `review_due` | A review trigger fired after approval (`review_trigger`: `overdue`, `breach`, `data_changed`, `rating_changed`) |
| `decommissioned` | The model is tagged `mrm_status=decommissioned` |

`stale` and the review triggers apply only to `approve` and `condition`. The view also shows the
latest reviewer decision, so that the queue can show models that a reviewer has passed but an
approver has not yet decided on, and `open_conditions_overdue`, the number of the approval's unmet
conditions past their due date. `model_facts.approved` (and so `mrm_metrics`, the executive
dashboard, the risk appetite and `board_summary()`) is true only in state `approved` or
`conditional` **and** the decision's evidence hash equals the current pack hash: the same test
as `is_approved()`, so reporting and the gate agree. In a standalone deployment where no system
publishes evidence packs, no version counts as approved there, whatever its `signoff_state`.

**Deployment rule.** Gate deployment on `is_approved(model_key, version)`. It follows contract
section 6 and adds the E-23 review triggers: true only when the latest approver decision is
`approve` or `condition`, that decision's `evidence_hash` is set and equals the version's current
hash in `evidence_packs`, and the state is `approved` or `conditional`. A missing hash on either
side, and a stale, overdue, breached, changed or decommissioned approval, return false. It reads
`signoff_decisions` through the view, never a tag, because a tag can be set by anyone with the
grant.

## Flow

1. **Owner submits.** The model owner (or developer) registers the version and requests review
   with **Request review** on the Model page (`POST /api/signoff/submissions`). The app records the
   request in `signoff_submissions` with the verified requester. A decision needs a request for
   its exact version (`409` otherwise) and takes `submitted_by` from the latest one. The
   `model_review=REQUESTED` tag can still signal intent, but it is not the submission record.
2. **Reviewer assesses.** The reviewer opens the model in the app, reads the evidence and the open
   findings, prints the evidence pack, and records a decision as `role = reviewer` with a rationale
   and any conditions.
3. **Approver decides.** The approver records `approve`, `condition` or `reject` as
   `role = approver`, together with the approved uses, limitations, the affirmed risk rating, the
   next review date and the evidence pack URI. The workflow stores the open findings and the pack
   version with the decision.
4. **Rules check.** Set the proposed rules `e23.approval.current_version` and
   `e23.approval.rejected` to `active`. The refresh job then flags any served version whose latest
   approver decision is not `approve` or `condition`, or is a rejection (any other value counts as
   one). Both read `approval_state`, which applies the same latest-row rule as `signoff_status`.
5. **Review cycle.** When `next_review_date` passes, the model moves to `review_due`. A new model
   version also returns it to `pending`, because decisions apply to one version.

## Write path

The app records reviewer and approver decisions from the Model page (**Record a decision**), or
through `POST /api/signoff/decisions` (see `/swagger`). The implementation is
`apps/mrm/mrm_app/signoff.py`. It keeps these properties:

- **Checked as the user, written by the app.** Every read and check runs with the user's
  forwarded token (`sql` scope). Only after they pass does the insert run with the app's service
  principal, the one identity that can write the decision tables. `decided_by` is the user from
  the proxy header, checked against the token (see
  [Who can write](#who-can-write-the-decision-tables)).
- **Separation of duties.** Review is independent from development: a reviewer or approver
  cannot be the model owner or the model developer (`details.developer`: the `mrm_developer` tag,
  else the identity that created the version). The approver of a version cannot be the person who
  reviewed it. An approval (`approve` or `condition`) needs a
  reviewer recommendation of `approve` or `condition` for the same version first; a rejection
  does not. The person who requested review of the version (`submitted_by`, from the latest
  `signoff_submissions` row) cannot decide on it; a `submitted_by` in the request body is
  ignored.
- **Complete decisions.** Every decision needs a rationale. `condition` needs a compensating
  mitigant (`conditions`) or a `justification` for using the model with known limitations (E-23
  3.4). An approver's conditions each need an accountable owner and a due date (`condition_owner`
  and `condition_due_date` on the form, or `{description, owner, due_date}` per condition), and are
  written to `signoff_conditions`.
- **Bound to evidence.** The app reads the version's current hash from `evidence_packs` at
  decision time and stores it with the decision. If the request carries the hash the decider was
  shown and the pack has changed since, the app answers `409`.
- **Conditions tracked.** **Mark met** on the Model page, or `POST /api/signoff/conditions/met`
  with a note, marks a condition met once, with `met_by` = the user. The condition's owner, the model owner and
  the model developer cannot mark it met. An approver's approval needs the approved uses, a next review date (Appendix 1) and the
  residual risk (`low`, `medium`, `high`), because E-23 says approval affirms "the assigned model
  risk rating and residual risk assessment". The affirmed risk rating defaults to the risk tier.
- **Risk-based authority (E-23 2.3).** The pack's `tier_policy` sets, per risk tier, the longest
  review interval and, optionally, the Unity Catalog groups whose members may review or approve.
  The next review date cannot be later than the interval allows, and membership is checked as the
  user with `is_account_group_member()`.
- **Security attestation (OSFI B-13, E-21).** Role `security` records the pre-deployment
  cybersecurity and operational-risk attestation for a served version (draft it with the
  `mrm-security-assessment` skill). `tier_policy.security_attestation` sets, per tier, `off`,
  `alert` (the `e23.deployment.security_attestation` rule flags a missing one) or `block` (an
  approver cannot approve the served version until it exists).
- **Decommissioned models** (`mrm_status=decommissioned`) can be rejected but not approved until
  they are reactivated.
- **Versionless models** (a vendor model registered as metadata only) are decided on without a
  version.
- **Review triggers (E-23 3.4).** After an approval, `signoff_status` moves the model to
  `review_due` and names the `review_trigger`: `overdue` (next review date passed), `breach` (a SQL
  alert on the model is triggered), `data_changed` (a lineage table's schema differs from the
  approval's `data_fingerprint`), or `rating_changed` (the tier tag is no longer the affirmed
  rating). `rating_status` is `provisional` before approval, `confirmed` after, `changed` if the
  tier moved.
- **Exemptions (E-23 2.2).** A model in the coverage report can be exempted as negligible risk:
  **Approve exemption** on the Overview, or `POST /api/signoff/exemptions` with a rationale. It is
  an approver decision `exempt`, attributed to the user, append-only; the owner cannot exempt their
  own model, and `tier_policy` tier `negligible` can name the approver group.
- **Current version only.** The request names the harvested version it decides on. If the
  registry has moved on, the app answers `409` and asks the user to reload.
- **Append only.** The app only inserts decisions. It never updates or deletes one; correct one by
  adding another. The single update is the contract's: marking a condition met, once.
- **Evidence captured.** `findings_snapshot` (the open findings at decision time) and
  `rule_pack_version` are stored with each decision, so it can be replayed against the evidence
  the approver saw.

Submission is a recorded request (step 1 above), not only a tag. Another system (the review app, a GRC tool) can write the same tables with its own service principal, as
long as it follows the data contract; the view counts its approver rows like the app's.

## Who can write the decision tables

Contract rule 6 asks each system to state who holds write access to the decision tables, because a
person with write access can insert or change an approver row from SQL. The accelerator's answer:

- **Only the app's service principal writes.** The setup job grants it `SELECT, MODIFY` on
  `signoff_decisions`, `signoff_conditions`, `signoff_submissions` and `control_attestations`
  (every table the app writes), and `SELECT` on the rest of the registry. People and groups hold
  `SELECT` only. Every write endpoint (review requests, decisions, **Mark met**, exemptions,
  remediation plans, board-pack approvals, and control attestations) runs every read and check with the user's own token, and then writes with
  the service principal's credentials, using parameterized `INSERT`s and the one guarded `UPDATE`
  that marks a condition met once (`met_at IS NULL`; the app answers `409` if it changed no row
  because another request marked it first). Decisions are never updated or deleted.
- **Write order.** A `condition` decision's rows in `signoff_conditions` are inserted first and
  the decision row last, with a `decision_id` generated by the app. Every reader joins a condition
  to its decision, so a condition row whose decision was never written is inert. A failure at
  any step leaves either nothing visible or the complete decision, never a `condition` approval
  without its conditions (contract rule 3), with no multi-statement transaction needed.
- **How `decided_by` is set.** It is the user that the Databricks Apps proxy supplies in
  `X-Forwarded-Email` (else `X-Forwarded-User`). Before any write the app compares it with
  `current_user()` on the user's forwarded token and refuses the request with `401` if it is
  missing or `403` if it differs. The row records `identity_source = 'app_proxy_header'` and
  `source_system = 'mrm_app'` (`control_attestations` has the same two columns, with the user as
  `attested_by`, and `signoff_submissions` with the user as `submitted_by`). The request body
  cannot set `submitted_by`, `decided_by`, `met_by`, `attested_by`, `identity_source` or
  `source_system`: a decision's `submitted_by` is the requester of the latest review request for
  its version. Independence (owner, developer, submitter, reviewer before approver), tier-policy and committee group
  membership, and the security attestation are all checked as the user. In local development
  (`MRM_LOCAL_DEV=1`, no proxy and no token) the app reads and writes with the same ambient
  credentials and records `identity_source = 'current_user'`. The app refuses that mode in the
  Databricks Apps runtime (`DATABRICKS_APP_NAME` or `DATABRICKS_APP_PORT` set), at startup and per
  request.
- **What remains trusted.** The service principal's credential (held by Databricks Apps), the
  Databricks Apps proxy that sets the identity headers, workspace and metastore admins, and the
  owners of the registry schema and tables, who can grant themselves `MODIFY`.

Operators should revoke direct and inherited `MODIFY` (and `ALL PRIVILEGES`) on these tables from
people and groups, and check that nobody but the app's service principal holds it:

```sql
-- People and groups read; only the app's service principal writes.
GRANT SELECT ON TABLE <catalog>.mrm_registry.signoff_decisions TO `mrm-reviewers`;
REVOKE MODIFY ON TABLE <catalog>.mrm_registry.signoff_decisions FROM `mrm-reviewers`;
REVOKE MODIFY ON TABLE <catalog>.mrm_registry.signoff_conditions FROM `mrm-approvers`;
REVOKE MODIFY ON TABLE <catalog>.mrm_registry.signoff_submissions FROM `mrm-owners`;
REVOKE MODIFY ON TABLE <catalog>.mrm_registry.control_attestations FROM `mrm-attesters`;
-- Also check grants inherited from the schema and catalog.
SHOW GRANTS ON TABLE <catalog>.mrm_registry.signoff_decisions;
SHOW GRANTS ON SCHEMA <catalog>.mrm_registry;
```

## One decision writer per deployment

A deployment has one system that records model sign-off, so that `signoff_status` and
`is_approved()` read one authoritative record. The bundle variable `decision_writer` names it:

| Value | Who records review requests, decisions and conditions met | The app |
|---|---|---|
| `accelerator` (default) | This app, as described above | Shows **Request review**, **Record a decision** and **Mark met** |
| `team9` | The FINS review app (`fins-ai-risk-signoff`), writing to this registry's contract tables with its own service principal | Refuses those three writes with `403`, hides the forms, and shows the published decisions |
| `import` | A job that imports a GRC system of record (for example SAS MRM or ServiceNow) | As for `team9` |

Exemptions, appetite remediation plans, board-pack approvals and control attestations are the
accelerator's own records and stay in the app whatever the writer. The variable is not a security
control on its own: grant `MODIFY` on `signoff_decisions`, `signoff_conditions` and
`signoff_submissions` to the chosen writer's service principal only (see
[Who can write](#who-can-write-the-decision-tables)), and run the contract's conformance checks
(`contracts/v0.3/conformance.sql`) after it is installed.

The shared tables, the minimum deployment rule (`contract_gate`), the vocabulary with the aliases
other systems write, the conformance checks and synthetic fixtures are in
[`contracts/v0.3/`](../contracts/v0.3/README.md), for the review app and other writers to install
or pin.

## Sign-off data contract 0.3

The FINS review app (`fins-ai-risk-signoff`) and this accelerator share one contract (draft 0.3,
2026-12-08; 0.1 was adopted on 2026-12-03) for sign-off decisions in Unity Catalog. The accelerator
implements it as follows.

**Aligned:** the existing `signoff_decisions` columns and names; the five new columns
(`evidence_hash`, `evidence_format`, `submitted_by`, `identity_source`, `source_system`);
`signoff_conditions`; `evidence_packs` as a source the accelerator reads and never writes; the
`stale` state and `open_conditions_overdue` in `signoff_status`; the state from the latest approver
row whatever its value or `source_system`, failing closed on any value other than `approve` or
`condition` (0.3); the deployment rule in `is_approved()`; the writer rules (rationale required,
separation of duties including `submitted_by`, taken from a recorded review request, complete
conditions with an owner and due date,
bound to the evidence read at decision time, current version only, append only); one point of
modification (rule 6: only the app's service principal writes); and `model_version` as STRING.

**What each side does** (contract section 7, the accelerator's column): decisions are written by
the app's service principal with `identity_source = 'app_proxy_header'`, carrying `evidence_hash`
when a pack exists (`409` if the pack changed since the page loaded); conditions are rows with a
mark-met action and `conditions` kept as the text list; evidence is read from the configured
`evidence_packs` for `stale` and the gate; status has `stale`, `open_conditions_overdue` and the
fail-closed latest-row rule; the gate is `is_approved()`, the contract's rule plus the E-23 review
triggers.

**Differences, kept because E-23 needs them or the accelerator's design rules do:**

| Contract 0.3 | Accelerator | Why |
|---|---|---|
| Roles `owner`, `reviewer`, `approver`; decisions `approve`, `condition`, `reject` | Also writes `security` and `committee` rows, and `exempt` and `remediate` decisions; remediation and board-pack rows use `appetite:<id>` / `board_report:<period>` keys with no version | B-13 / E-21 attestation (3.5), negligible-risk exemptions (2.2), appetite remediation (1.2) and board reporting (1.1). `security` and `committee` rows never affect the state; an `exempt` row on an approver version would make it `rejected` (fail closed), and exemptions name models outside the inventory with no version |
| Reviewer step optional | An approval needs a reviewer recommendation of `approve` or `condition` for the version, by a different person | E-23 3.4 independent review. Enforced by the writer, not the view: a decision written by another system is shown as recorded |
| `condition` has at least one condition row | `condition` with a `justification` and no conditions is accepted | E-23 3.4 allows approval with known limitations on a stakeholder justification. When conditions are given, each has an owner and a due date |
| Separation of duties: not the owner or `submitted_by`; approver not the reviewer | Also not the model developer; tier-policy group membership; appetite block; security attestation per tier; no approval of a decommissioned model. `submitted_by` is the verified requester of the latest review request for the version (`signoff_submissions`), and a decision with no request is refused | E-23 3.4 independence, 2.3 intensity, 1.2 appetite, 3.5, 3.6 |
| An approval's other fields optional | Approved uses, next review date and residual risk required | E-23 Appendix 1 and 3.4 ("affirms … residual risk assessment") |
| Deployment rule: latest approver decision approves and its hash matches | `is_approved()`: the contract's rule (false when either hash is missing), and also false on a review trigger (overdue, breach, data change, rating change) or decommission | E-23 3.4 review triggers |
| Version tags `mrm_signoff_state`, `mrm_signoff_decision_id`, `mrm_signoff_evidence_hash` are optional (section 6); a system that sets them uses these names | Not written | The accelerator never changes the assets it governs, and the contract's own rule reads the table, not the tag. A deployment job can set them from `signoff_status` if a site wants them |
| `identity_source` `current_user` or `app_proxy_header` | `app_proxy_header`, as the review app: the app's service principal writes, so no person holds write access to the decision tables; the header is checked against `current_user()` on the user's token first | Contract rule 6, one point of modification. `current_user` only in local development |
| `evidence_hash` null only for pre-contract decisions | Null when no pack has been published for the version; `stale` needs both hashes, and `is_approved()` is false without them | The accelerator does not build packs. `data_fingerprint` and `findings_snapshot` still bind every decision to its data and findings |
| Marking a condition met: who may is open | Not the condition's owner, the model owner or the developer | Independent verification of a mitigant |
| Where the tables live (still open) | Decisions and conditions in the accelerator's registry schema (`registry_schema`, default `mrm_registry`); `evidence_packs` from the configured source, anywhere | `signoff_status` reads the decision tables from that schema and the packs from the `evidence_packs` variable |

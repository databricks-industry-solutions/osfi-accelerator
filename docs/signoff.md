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
| Model owner, model reviewer, model approver | The E-23 model stakeholder roles (`role` = `owner`, `reviewer` or `approver`) |
| `approve` | The model is suitable for its intended use as submitted |
| `condition` | Approved with conditions or compensating mitigants (E-23: approved "despite identified weaknesses or limitations") |
| `reject` | Not approved for use |
| Evidence pack | The model's harvested evidence, findings and decision history at the time of the decision. The app's Model page prints it |

## Data contract

`signoff_decisions` holds one row per decision. The setup job creates the table; the sign-off
workflow writes to it. The harvester never writes to it, and pruning never purges it.

| Column | Meaning |
|---|---|
| `decision_id` | Unique id of the decision |
| `model_key`, `model_version` | The model and the version decided on |
| `role` | `owner`, `reviewer` or `approver` |
| `decision` | `approve`, `condition` or `reject` |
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

The `signoff_status` view has one row per inventory model. It takes the latest **approver**
decision for the harvested version and derives `signoff_state`:

| State | When |
|---|---|
| `pending` | No approver decision for this version |
| `approved` | Latest decision is `approve` |
| `conditional` | Latest decision is `condition` |
| `rejected` | Latest decision is `reject` |
| `review_due` | The decision's `next_review_date` has passed |

The view also shows the latest reviewer decision, so that the queue can show models that a
reviewer has passed but an approver has not yet decided on.

## Flow

1. **Owner submits.** The model owner registers the version and requests review, for example
   with the `model_review=REQUESTED` tag.
2. **Reviewer assesses.** The reviewer opens the model in the app, reads the evidence and the open
   findings, prints the evidence pack, and records a decision as `role = reviewer` with a rationale
   and any conditions.
3. **Approver decides.** The approver records `approve`, `condition` or `reject` as
   `role = approver`, together with the approved uses, limitations, the affirmed risk rating, the
   next review date and the evidence pack URI. The workflow stores the open findings and the pack
   version with the decision.
4. **Rules check.** Set the proposed rules `e23.approval.current_version` and
   `e23.approval.rejected` to `active`. The refresh job then flags any served version that lacks an
   approval, or that has been rejected.
5. **Review cycle.** When `next_review_date` passes, the model moves to `review_due`. A new model
   version also returns it to `pending`, because decisions apply to one version.

## Write path

The app records reviewer and approver decisions from the Model page (**Record a decision**), or
through `POST /api/signoff/decisions` (see `/swagger`). The implementation is
`apps/mrm/mrm_app/signoff.py`. It keeps these properties:

- **Runs as the signed-in user.** The insert runs with the user's forwarded token (`sql` scope).
  `decided_by` is `current_user()` on the warehouse, not a request header, and Unity Catalog
  grants decide who can write. Grant `MODIFY` on `signoff_decisions` to the review and approval
  groups only; everyone else can still read the evidence.
- **Separation of duties.** Review is independent from development: a reviewer or approver
  cannot be the model owner or the model developer (`details.developer`: the `mrm_developer` tag,
  else the identity that created the version). The approver of a version cannot be the person who
  reviewed it. An approval (`approve` or `condition`) needs a
  reviewer recommendation of `approve` or `condition` for the same version first; a rejection
  does not.
- **Complete decisions.** Every decision needs a rationale. `condition` needs a compensating
  mitigant (`conditions`) or a `justification` for using the model with known limitations (E-23
  3.4). An approver's approval needs the approved uses, a next review date (Appendix 1) and the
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
  an approver decision `exempt`, recorded as the user, append-only; the owner cannot exempt their
  own model, and `tier_policy` tier `negligible` can name the approver group.
- **Current version only.** The request names the harvested version it decides on. If the
  registry has moved on, the app answers `409` and asks the user to reload.
- **Append only.** The app only inserts. It never updates or deletes a decision; correct one by
  adding another.
- **Evidence captured.** `findings_snapshot` (the open findings at decision time) and
  `rule_pack_version` are stored with each decision, so it can be replayed against the evidence
  the approver saw.

Owner submission stays a tag on the model version (`model_review=REQUESTED`, step 1 above). A GRC
system or a notebook can write to the same table instead of the app, as long as it follows the
data contract and the properties above.

```sql
-- Who can record decisions (run once, as the schema owner)
GRANT MODIFY ON TABLE <catalog>.mrm_registry.signoff_decisions TO `mrm-reviewers`;
GRANT MODIFY ON TABLE <catalog>.mrm_registry.signoff_decisions TO `mrm-approvers`;
```

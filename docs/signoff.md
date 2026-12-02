# Model sign-off (notional path)

E-23 Principle 3.4 expects an independent model review and a model approval decision. The
approval decision "typically involves two components": whether the model is suitable for its
intended use, and an affirmation of the assigned model risk rating. A model "may be approved
despite identified weaknesses or limitations provided that compensating mitigants are in place".
Appendix 1 asks the inventory to record the model reviewer, the model approver, the approved uses,
the limitations, the date of the most recent review, and the next review date.

This accelerator records the **outcome** of sign-off and checks it with rules. It does not record
the review itself. This first version has the data contract, the status view, a read-only app tab
and two proposed rules. The write path, which records decisions, is the next piece of work.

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

## Write path (next)

The write path should keep these properties:

- **Run as the signed-in user.** Decisions are written on behalf of that user, so `decided_by` is
  the person's identity and Unity Catalog grants control who can write.
- **Enforce separation of duties.** The approver must not be the model owner, and the reviewer must
  not be the developer. Check this in the workflow, and grant `MODIFY` on `signoff_decisions` only
  to the review and approval groups.
- **Append only.** Never update or delete a decision. Correct a decision by adding a new one.
- **Capture the evidence.** Store `findings_snapshot` and `rule_pack_version` with the decision,
  so that it can be replayed against the evidence that the approver saw.

The write path could be a form in the app (a POST that runs as the user and needs the `sql`
scope), a notebook, or an integration with a GRC system that writes to the same table. It only
has to follow the data contract above.

# Sign-off data contract 0.3: shared SQL

The sign-off data contract (draft 0.3, owner Wes Dias, FINS Team 9) lets several systems record
and read the same sign-off decisions in Unity Catalog: this accelerator, the FINS review app
(`fins-ai-risk-signoff`), a GRC import, and the optional Unity Gateway enforcement module. This
folder is the contract as files that those systems install or pin. It is SQL and test data, not a
Python package.

| File | What it is |
|---|---|
| `schema.sql` | The shared tables: `signoff_decisions`, `signoff_conditions`, `signoff_submissions`, `evidence_packs`. Generated from the accelerator's setup code by `scripts/export_contracts.py`; a test fails if they differ |
| `gate.sql` | View `contract_gate`: the minimum deployment rule (contract sections 3.4 and 6). Latest approver row is `approve` or `condition` and its evidence hash equals the current pack hash |
| `vocab.sql` | View `contract_vocab`: roles, decisions and pre-validation verdicts, with the aliases other systems write (`over`, `na`, `approve_with_conditions`) |
| `conformance.sql` | Writer checks (contract section 4). Each query must return zero rows |
| `fixtures/` | Synthetic decisions, packs and the expected gate result, plus rows each conformance check must flag |

## How to use it

1. Agree one location for the tables (contract open item 1). Replace `{catalog}` and `{schema}`
   in the files with it.
2. Install `schema.sql` once. The accelerator's setup job already creates these tables in its
   registry schema; another system can write to them there instead of creating its own.
3. Set the one decision writer for the deployment. In the accelerator bundle this is the
   variable `decision_writer` (`accelerator`, `team9` or `import`). The app refuses its own
   model sign-off writes unless it is `accelerator`. Grant `MODIFY` on the decision tables to the
   writer's service principal only.
4. Run `conformance.sql` after the writer is installed and on a schedule. A returned row is a
   violation.
5. Gate on `gate.sql` (`contract_approved`), or on the accelerator's `is_approved()`, which
   applies the same rule plus the E-23 review triggers and decommissioning. A system may be
   stricter than `contract_gate`; it may not be looser.

## Pinning

Pin a tag of this repository (for example `contracts-v0.3`) and copy the folder. A change to a
contract table changes `schema.sql` here first, in a pull request that the contract owner
reviews.

## Not in 0.3

- `published_by` (the service that wrote a row, separate from the human in `decided_by`) is
  proposed for 0.3.1. Until then `source_system` and `identity_source` record the writer.
- Unity Gateway bindings, enforcement actions and runtime evidence belong to the optional
  gateway module, which versions them itself.

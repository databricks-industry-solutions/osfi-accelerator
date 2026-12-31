# Contract fixtures

Synthetic rows that every writer and reader of the sign-off data contract can test against.
`tests/test_contracts.py` loads them into SQLite and runs `../gate.sql` and `../conformance.sql`
unchanged (apart from the `{catalog}.{schema}.` prefix).

| File | Rows |
|---|---|
| `signoff_decisions.json` | Decisions covering each gate case |
| `evidence_packs.json` | Current packs; one version has two builds, so the latest `built_at` counts |
| `expected_gate.json` | `contract_approved` per (`model_key`, `model_version`) |
| `nonconforming.json` | One row per conformance check that must be flagged |

Hashes are 64-character placeholders, not hashes of real packs.

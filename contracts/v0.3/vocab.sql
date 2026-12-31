-- Shared vocabulary (sign-off data contract 0.3, and the pre-validation verdicts shared with
-- fsi-mrm). A view, so readers translate other systems' values without changing them.
-- kind: role | decision | verdict. canonical is the contract value; alias is a value another
-- system writes (fsi-mrm writes 'over' and 'na').
CREATE OR REPLACE VIEW {catalog}.{schema}.contract_vocab AS
SELECT * FROM (VALUES
    ('role', 'owner', 'owner'),
    ('role', 'reviewer', 'reviewer'),
    ('role', 'approver', 'approver'),
    ('decision', 'approve', 'approve'),
    ('decision', 'condition', 'condition'),
    ('decision', 'approve_with_conditions', 'condition'),
    ('decision', 'reject', 'reject'),
    ('verdict', 'ready', 'ready'),
    ('verdict', 'strengthen', 'strengthen'),
    ('verdict', 'missing', 'missing'),
    ('verdict', 'over_indexed', 'over_indexed'),
    ('verdict', 'over', 'over_indexed'),
    ('verdict', 'deferred', 'deferred'),
    ('verdict', 'not_applicable', 'not_applicable'),
    ('verdict', 'na', 'not_applicable')
) AS v(kind, alias, canonical);

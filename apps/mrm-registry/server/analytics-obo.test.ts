import { readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

// AppKit runs `<key>.sql` as the app service principal and `<key>.obo.sql`
// on-behalf-of the requesting user. This governance app must bound every
// analytics query by the signed-in user's Unity Catalog grants, so every
// query file must use the `.obo.sql` form. Lock that contract here.
describe('analytics query execution context', () => {
  const queriesDir = fileURLToPath(new URL('../config/queries', import.meta.url));
  const sqlFiles = readdirSync(queriesDir).filter((f) => f.endsWith('.sql'));

  it('ships at least one analytics query', () => {
    expect(sqlFiles.length).toBeGreaterThan(0);
  });

  it('runs every analytics query on-behalf-of the user (.obo.sql)', () => {
    const notObo = sqlFiles.filter((f) => !f.endsWith('.obo.sql'));
    expect(notObo).toEqual([]);
  });
});

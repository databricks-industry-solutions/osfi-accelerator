import { describe, expect, it } from 'vitest';
import { GENIE_SPACE_ENV, GENIE_SPACE_PROPERTY, exportGenieSpaceEnv, spaceIdFromSchema } from './genie-space';

describe('spaceIdFromSchema', () => {
  it('reads the space id from the schema properties', () => {
    expect(spaceIdFromSchema({ properties: { [GENIE_SPACE_PROPERTY]: 'abc123' } })).toBe('abc123');
  });

  it('uses the property key written by setup', () => {
    expect(GENIE_SPACE_PROPERTY).toBe('osfi_mrm.genie_space_id');
  });

  it('returns undefined when setup has not recorded a space', () => {
    expect(spaceIdFromSchema({})).toBeUndefined();
    expect(spaceIdFromSchema({ properties: {} })).toBeUndefined();
    expect(spaceIdFromSchema({ properties: { [GENIE_SPACE_PROPERTY]: '' } })).toBeUndefined();
    expect(spaceIdFromSchema(null)).toBeUndefined();
  });
});

describe('exportGenieSpaceEnv', () => {
  it('sets the env var the genie plugin manifest requires', () => {
    const env: Record<string, string | undefined> = {};
    exportGenieSpaceEnv('abc123', env);
    expect(GENIE_SPACE_ENV).toBe('DATABRICKS_GENIE_SPACE_ID');
    expect(env).toEqual({ DATABRICKS_GENIE_SPACE_ID: 'abc123' });
  });

  it('leaves the env untouched when no space is recorded', () => {
    const env: Record<string, string | undefined> = {};
    exportGenieSpaceEnv(undefined, env);
    expect(env).toEqual({});
  });
});

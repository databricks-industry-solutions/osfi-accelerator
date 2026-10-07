import { describe, expect, it } from 'vitest';
import { withRegistry } from './registry-params';

describe('withRegistry', () => {
  const cfg = { catalog: 'cat', schema: 'reg' };

  it('suspends until config and params are available', () => {
    expect(withRegistry(null, {})).toBeNull();
    expect(withRegistry(cfg, null)).toBeNull();
  });

  it('adds catalog and schema as bound string parameters, keeping existing ones', () => {
    const out = withRegistry(cfg, { model_key: 'k' }) as Record<string, unknown>;
    expect(Object.keys(out).sort()).toEqual(['catalog', 'model_key', 'schema']);
    expect(JSON.stringify(out.catalog)).toContain('cat');
    expect(JSON.stringify(out.schema)).toContain('reg');
    expect(out.model_key).toBe('k');
  });
});

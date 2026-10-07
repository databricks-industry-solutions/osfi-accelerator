import { describe, expect, it } from 'vitest';
import { cell } from './cell';

describe('cell', () => {
  it('formats scalars and applies the fallback to null/undefined', () => {
    expect(cell('a')).toBe('a');
    expect(cell(3)).toBe('3');
    expect(cell(false)).toBe('false');
    expect(cell(null, '—')).toBe('—');
    expect(cell(undefined)).toBe('');
  });

  it('JSON-stringifies objects instead of [object Object]', () => {
    expect(cell({ a: 1 })).toBe('{"a":1}');
  });
});

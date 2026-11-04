import { describe, expect, it } from 'vitest';
import { errorDetails } from './error-details';

describe('errorDetails', () => {
  const err = Object.assign(new Error('boom'), { stack: 'Error: boom\n  at render (App.tsx:1)' });
  const info = { componentStack: '\n  at Overview\n  at App' };

  it('returns null in production so no internals reach the user', () => {
    expect(errorDetails(err, info, false)).toBeNull();
  });

  it('returns null when there is no error', () => {
    expect(errorDetails(null, info, true)).toBeNull();
  });

  it('exposes message, component stack, and stack trace only in development', () => {
    const details = errorDetails(err, info, true);
    expect(details).not.toBeNull();
    expect(details?.message).toContain('boom');
    expect(details?.componentStack).toContain('Overview');
    expect(details?.stack).toContain('App.tsx:1');
  });
});

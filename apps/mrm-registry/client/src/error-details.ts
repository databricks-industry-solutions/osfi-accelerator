export interface ErrorDetails {
  message: string;
  componentStack?: string;
  stack?: string;
}

/**
 * Decide what, if anything, to surface to the user for a caught error.
 *
 * In production (`showDetails === false`) this returns `null` so the UI shows
 * only a generic message — error text, component stacks, and raw stack traces
 * must never reach an end user's browser in a governance app. Details are
 * returned only in development to aid debugging.
 */
export function errorDetails(
  error: Error | null,
  errorInfo: { componentStack?: string | null } | null,
  showDetails: boolean,
): ErrorDetails | null {
  if (!showDetails || !error) {
    return null;
  }
  return {
    message: error.toString(),
    componentStack: errorInfo?.componentStack ?? undefined,
    stack: error.stack ?? undefined,
  };
}

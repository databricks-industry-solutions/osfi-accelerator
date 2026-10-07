/**
 * Stable row transform for AppKit DataTable.
 *
 * AppKit's TableWrapper calls `transform(data)` on EVERY render (unmemoized) and
 * feeds the result straight into `useReactTable`'s `data`. An inline transform
 * (`data.map(...)`) returns a NEW array every render, so TanStack sees `data`
 * change on every render and its default auto-reset (autoResetPageIndex, …)
 * fires a state update → re-render → new array → … an unbounded re-render loop
 * that hangs the main thread (Chromium RESULT_CODE_HUNG) on the first
 * interaction.
 *
 * `cacheRows` caches the mapped output keyed by the INPUT array's identity
 * (`useAnalyticsQuery` keeps `data` referentially stable between renders until a
 * new result arrives), so the output ref is stable while the query result is
 * unchanged and recomputes exactly once when new data arrives. Pass one WeakMap
 * per DataTable (query results are distinct arrays per query, so no collision).
 */
export function cacheRows<T extends object, R>(
  cache: WeakMap<object, unknown[]>,
  rows: T[],
  map: (row: T) => R,
): R[] {
  const hit = cache.get(rows);
  if (hit) return hit as R[];
  const out = rows.map(map);
  cache.set(rows, out);
  return out;
}

/**
 * ModelDetail — model drill-down view for the MRM Registry app.
 *
 * Surfaces four data sections for a chosen model:
 *  1. Inventory summary  – registration status, type, champion version, endpoint
 *  2. E-23 Gap Findings  – DataTable with severity-coloured badges
 *  3. Model Lineage      – DataTable with provenance badges (native / asserted)
 *  4. Monitoring Metrics – DataTable (plain tabular)
 *
 * App.tsx mounts this component as the Model tab; it is self-contained
 * and owns its own model selection state.
 *
 * Design notes
 * ─────────────
 * • All parameterised query params are memoised with useMemo — new object
 *   references on every render would cause an infinite refetch loop.
 * • autoStart is derived from whether a model key is selected so that none
 *   of the four parameterised queries fire until the user makes a selection.
 *   ❌ `enabled` is NOT a valid option (React Query pattern, not AppKit).
 * • Severity colours are expressed as semantic CSS tokens from the AppKit-UI
 *   stylesheet — never raw hex or Tailwind palette utilities, which break
 *   dark mode.
 */

import { useState, useMemo } from 'react';
import {
  useAnalyticsQuery,
  Alert,
  AlertDescription,
  AlertTitle,
  Badge,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  DataTable,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@databricks/appkit-ui/react';
import { flexRender } from '@tanstack/react-table';
import { sql } from '@databricks/appkit-ui/js';
import { SeverityBadge } from '@/severity';
import { ProvenanceHover } from '@/ProvenanceHover';
import { cell } from '@/cell';
import { useRegistryConfig } from '@/registry-context';
import { withRegistry } from '@/registry-params';

// Note: gapsRowCache / lineageRowCache removed — we now use DataTable
// children (full-control) mode with useMemo-stable column definitions.
// No transform prop → processedData = raw query data (referentially stable
// per useAnalyticsQuery), so TanStack auto-reset never fires. No hang.

// ── Provenance helpers ────────────────────────────────────────────────────────

/** Provenance badge distinguishing native (MLflow lineage) from asserted. */
function ProvenanceBadge({ provenance }: { provenance: string | null | undefined }) {
  const p = (provenance ?? '').toLowerCase();
  if (p === 'native') {
    return (
      <Badge style={{ backgroundColor: 'var(--success)', color: 'var(--success-foreground)' }}>
        native
      </Badge>
    );
  }
  return <Badge variant="outline">{provenance ?? '—'}</Badge>;
}

// ── Shared sub-components ─────────────────────────────────────────────────────

/** Skeleton placeholder sized to match a small table or card body. */
function SectionSkeleton() {
  return (
    <div className="space-y-2">
      <Skeleton className="h-4 w-3/4" />
      <Skeleton className="h-4 w-1/2" />
      <Skeleton className="h-4 w-2/3" />
      <Skeleton className="h-4 w-3/5" />
    </div>
  );
}

/** Destructive alert for section-level fetch errors. */
function SectionError({ title, message }: { title: string; message: string }) {
  return (
    <Alert variant="destructive">
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>{message}</AlertDescription>
    </Alert>
  );
}

/** Empty state for a section that returned zero rows. */
function SectionEmpty({ label }: { label: string }) {
  return (
    <Empty>
      <EmptyHeader>
        <EmptyTitle>{label}</EmptyTitle>
      </EmptyHeader>
    </Empty>
  );
}

// ── ModelDetail component ─────────────────────────────────────────────────────

export function ModelDetail() {
  // ── State ──────────────────────────────────────────────────────────────────

  const [modelKey, setModelKey] = useState<string | undefined>(undefined);

  // ── Models list for the selector ───────────────────────────────────────────

  // Memoize the empty params object so `useAnalyticsQuery` gets a stable
  // reference across renders and never triggers an infinite refetch.
  const cfg = useRegistryConfig();
  const emptyParams = useMemo(() => withRegistry(cfg, {}), [cfg]);

  const {
    data: modelsList,
    loading: modelsListLoading,
    error: modelsListError,
  } = useAnalyticsQuery('models_list', emptyParams, {
    autoStart: !!emptyParams,
  });

  // ── Parameterised query params ─────────────────────────────────────────────

  // `modelParams` — used by useAnalyticsQuery for the inventory section.
  // Returns null when no model is selected; null is a valid value for the
  // `parameters` argument (it suspends the query together with autoStart).
  const modelParams = useMemo(
    () => withRegistry(cfg, modelKey ? { model_key: sql.string(modelKey) } : null),
    [cfg, modelKey],
  );

  // `tableParams` — used by DataTable for the gaps / lineage / monitoring
  // sections.  Falls back to {} (no-op) when no model is selected, but the
  // DataTable sections only render when modelKey is defined.
  const tableParams = useMemo(
    () => withRegistry(cfg, modelKey ? { model_key: sql.string(modelKey) } : {}) ?? {},
    [cfg, modelKey],
  );

  // ── Inventory query ────────────────────────────────────────────────────────

  // autoStart is tied to modelKey: false → deferred (no query on mount),
  // true → fires as soon as modelKey is set.  The hook's internal useEffect
  // re-runs when autoStart flips from false→true, which is when we want the
  // query to run.  ❌ `enabled` is NOT a valid AppKit option.
  const {
    data: inventoryData,
    loading: inventoryLoading,
    error: inventoryError,
  } = useAnalyticsQuery('model_inventory', modelParams, { autoStart: !!modelKey });

  // Convenience alias — model_inventory returns at most one row per model_key.
  const inventoryRow = inventoryData?.[0];

  // ── Render ─────────────────────────────────────────────────────────────────

  return (
    <div className="w-full min-w-0 space-y-6">
      {/* ── Model selector ────────────────────────────────────────────────── */}

      <div className="max-w-md space-y-2">
        <Label htmlFor="model-selector">Model</Label>

        {modelsListError && (
          <SectionError
            title="Could not load model list"
            message={modelsListError}
          />
        )}

        {modelsListLoading && !modelsListError && (
          <Skeleton className="h-10 w-full" />
        )}

        {!modelsListLoading && !modelsListError && (
          <Select
            value={modelKey ?? ''}
            onValueChange={(v) => setModelKey(v || undefined)}
          >
            <SelectTrigger id="model-selector">
              <SelectValue placeholder="Select a model to view its MRM record…" />
            </SelectTrigger>
            <SelectContent>
              {modelsList?.map((m) => (
                <SelectItem key={m.model_key} value={m.model_key}>
                  {m.model_key}
                </SelectItem>
              ))}
              {modelsList?.length === 0 && (
                <SelectItem value="__empty__" disabled>
                  No models found
                </SelectItem>
              )}
            </SelectContent>
          </Select>
        )}
      </div>

      {/* ── No model selected ─────────────────────────────────────────────── */}

      {!modelKey && (
        <Empty>
          <EmptyHeader>
            <EmptyTitle>Select a model to view its MRM record</EmptyTitle>
            <EmptyDescription>
              Choose a model from the selector above to see its inventory,
              gap analysis, lineage, and monitoring metrics.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}

      {/* ── Model-level sections (only when a model is chosen) ────────────── */}

      {modelKey && (
        <div className="space-y-6">

          {/* ── 1. Inventory summary ──────────────────────────────────────── */}

          <Card>
            <CardHeader>
              <CardTitle>Inventory Summary</CardTitle>
            </CardHeader>
            <CardContent>
              {inventoryLoading && <SectionSkeleton />}

              {!inventoryLoading && inventoryError && (
                <SectionError
                  title="Failed to load inventory"
                  message={inventoryError}
                />
              )}

              {!inventoryLoading && !inventoryError && inventoryData?.length === 0 && (
                <SectionEmpty label="No inventory record found for this model" />
              )}

              {!inventoryLoading && !inventoryError && inventoryRow !== undefined && (
                <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
                  <dt className="text-muted-foreground"><ProvenanceHover k="inv_registration_status">Registration status</ProvenanceHover></dt>
                  <dd className="font-medium">{inventoryRow.registration_status}</dd>

                  <dt className="text-muted-foreground"><ProvenanceHover k="inv_model_type">Model type</ProvenanceHover></dt>
                  <dd className="font-medium">{inventoryRow.model_type}</dd>

                  <dt className="text-muted-foreground"><ProvenanceHover k="inv_champion_version">Champion version</ProvenanceHover></dt>
                  <dd className="font-medium">{inventoryRow.champion_version ?? '—'}</dd>

                  <dt className="text-muted-foreground"><ProvenanceHover k="inv_endpoint_name">Endpoint</ProvenanceHover></dt>
                  <dd className="font-medium">{inventoryRow.endpoint_name ?? '—'}</dd>

                  <dt className="text-muted-foreground"><ProvenanceHover k="inv_owner">Owner</ProvenanceHover></dt>
                  <dd className="font-medium">{inventoryRow.owner}</dd>

                  <dt className="text-muted-foreground"><ProvenanceHover k="inv_use_case">Use case</ProvenanceHover></dt>
                  <dd className="font-medium">{inventoryRow.use_case}</dd>

                  <dt className="text-muted-foreground"><ProvenanceHover k="inv_inference_table">Inference table</ProvenanceHover></dt>
                  <dd className="font-medium truncate">
                    {inventoryRow.inference_table ?? '—'}
                  </dd>

                  <dt className="text-muted-foreground"><ProvenanceHover k="inv_harvested_at">Last harvested</ProvenanceHover></dt>
                  <dd className="font-medium">{inventoryRow.harvested_at}</dd>
                </dl>
              )}
            </CardContent>
          </Card>

          {/* ── 2. E-23 Gap Findings ──────────────────────────────────────── */}
          {/*
           * Full-control (children) mode: column defs are useMemo-stable so
           * TanStack sees no data change on re-render → no auto-reset loop.
           * No transform prop → raw query data is fed to useReactTable, which
           * is referentially stable from useAnalyticsQuery.
           */}
          <Card>
            <CardHeader>
              <CardTitle><ProvenanceHover k="gap_findings">E-23 Gap Findings</ProvenanceHover></CardTitle>
            </CardHeader>
            <CardContent>
              <DataTable
                queryKey="model_gaps"
                parameters={tableParams}
              >
                {(table) => (
                  <div className="w-full overflow-x-auto rounded-md border border-border">
                    <Table>
                      <TableHeader>
                        {table.getHeaderGroups().map((hg) => (
                          <TableRow key={hg.id}>
                            {hg.headers.map((h) => (
                              <TableHead key={h.id}>{flexRender(h.column.columnDef.header, h.getContext())}</TableHead>
                            ))}
                          </TableRow>
                        ))}
                      </TableHeader>
                      <TableBody>
                        {table.getRowModel().rows.map((row) => {
                          const raw = row.original as Record<string, unknown>;
                          return (
                            <TableRow key={row.id}>
                              <TableCell>{cell(raw.dimension)}</TableCell>
                              <TableCell><SeverityBadge severity={cell(raw.severity)} /></TableCell>
                              <TableCell>{cell(raw.message)}</TableCell>
                              <TableCell className="text-muted-foreground text-xs">{cell(raw.detail)}</TableCell>
                            </TableRow>
                          );
                        })}
                      </TableBody>
                    </Table>
                  </div>
                )}
              </DataTable>
            </CardContent>
          </Card>

          {/* ── 3. Model Lineage ──────────────────────────────────────────── */}
          {/*
           * Full-control mode with ProvenanceBadge rendered correctly.
           */}
          <Card>
            <CardHeader>
              <CardTitle><ProvenanceHover k="lineage">Model Lineage</ProvenanceHover></CardTitle>
            </CardHeader>
            <CardContent>
              <DataTable
                queryKey="model_lineage"
                parameters={tableParams}
              >
                {(table) => (
                  <div className="w-full overflow-x-auto rounded-md border border-border">
                    <Table>
                      <TableHeader>
                        {table.getHeaderGroups().map((hg) => (
                          <TableRow key={hg.id}>
                            {hg.headers.map((h) => (
                              <TableHead key={h.id}>{flexRender(h.column.columnDef.header, h.getContext())}</TableHead>
                            ))}
                          </TableRow>
                        ))}
                      </TableHeader>
                      <TableBody>
                        {table.getRowModel().rows.map((row) => {
                          const raw = row.original as Record<string, unknown>;
                          return (
                            <TableRow key={row.id}>
                              <TableCell>{cell(raw.edge_type)}</TableCell>
                              <TableCell className="font-mono text-xs">{cell(raw.target)}</TableCell>
                              <TableCell><ProvenanceBadge provenance={cell(raw.provenance)} /></TableCell>
                              <TableCell>{cell(raw.context)}</TableCell>
                            </TableRow>
                          );
                        })}
                      </TableBody>
                    </Table>
                  </div>
                )}
              </DataTable>
            </CardContent>
          </Card>

          {/* ── 4. Monitoring Metrics ─────────────────────────────────────── */}
          {/*
           * Plain DataTable — no custom column rendering needed.
           */}
          <Card>
            <CardHeader>
              <CardTitle><ProvenanceHover k="monitoring">Monitoring Metrics</ProvenanceHover></CardTitle>
            </CardHeader>
            <CardContent>
              <DataTable
                queryKey="model_monitoring"
                parameters={tableParams}
              />
            </CardContent>
          </Card>

        </div>
      )}
    </div>
  );
}

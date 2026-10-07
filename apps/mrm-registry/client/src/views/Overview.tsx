/**
 * Overview — scorecard overview view for the MRM Registry app .
 *
 * Surfaces three data sections:
 *  1. KPI row       – five aggregate metrics from the `kpis` query, each with
 *                     a lucide icon, a severity badge (severity tiles only),
 *                     and a footer ProvenanceHover linking to the source table.
 *  2. Severity chart – DonutChart of gap counts by severity
 *  3. Scorecard table – per-model gap scorecard with severity badges
 *
 * Stat tiles carry an icon, a severity badge and a provenance footer; the severity
 * chart is a DonutChart with section-level ProvenanceHover on the CardTitle labels.
 */

import { useMemo } from 'react';
import type { ComponentType } from 'react';
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Card,
  CardContent,
  CardFooter,
  CardHeader,
  CardTitle,
  BarChart,
  DataTable,
  DonutChart,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  useAnalyticsQuery,
} from '@databricks/appkit-ui/react';
import { flexRender } from '@tanstack/react-table';
import { AlertTriangle, Boxes, Info as InfoIcon, ShieldAlert } from 'lucide-react';
import { ProvenanceHover } from '@/ProvenanceHover';
import { SeverityBadge } from '@/severity';
import { cell } from '@/cell';
import { useRegistryConfig } from '@/registry-context';
import { withRegistry } from '@/registry-params';

// scorecardRowCache removed: we use DataTable children (full-control) mode
// with no transform prop — raw query data from useAnalyticsQuery is
// referentially stable, so TanStack auto-reset never fires. No hang.

const KPI_SKELETON_KEYS = ['models', 'with-gaps', 'high', 'warn', 'info'];

// ── KPI tile sub-component ────────────────────────────────────────────────────

interface KpiTileProps {
  /** Descriptive label shown in the card header */
  label: string;
  /** Numeric value (may arrive as string from SQL BIGINT — always coerce) */
  value: number;
  /**
   * Optional CSS token string used as a top-border accent and value colour.
   * Omit for neutral (non-severity) tiles.
   */
  accentColor?: string;
  /** Lucide icon component rendered in the header's trailing slot */
  icon: ComponentType<{ className?: string }>;
  /** Key into the PROVENANCE map — governs the footer hover popover */
  provenanceKey: string;
  /** Short label rendered inside the ProvenanceHover trigger in the footer */
  footerLabel: string;
  /**
   * For severity tiles: renders a small SeverityBadge below the value.
   * Omit for neutral (non-severity) tiles.
   */
  severity?: 'high' | 'warn' | 'info';
}

function KpiTile({
  label,
  value,
  accentColor,
  icon: Icon,
  provenanceKey,
  footerLabel,
  severity,
}: KpiTileProps) {
  return (
    <Card
      style={
        accentColor ? { borderTop: `3px solid ${accentColor}` } : undefined
      }
    >
      {/* flex-row with icon in the trailing slot */}
      <CardHeader className="flex flex-row items-center justify-between pb-2 space-y-0">
        <CardTitle className="text-sm font-medium text-muted-foreground">
          {label}
        </CardTitle>
        <Icon className="size-4 text-muted-foreground" />
      </CardHeader>
      <CardContent>
        <p
          className="text-3xl font-bold"
          style={accentColor ? { color: accentColor } : undefined}
        >
          {/* SQL BIGINT typed as number may arrive as string at runtime */}
          {Number(value).toFixed(0)}
        </p>
        {/* Severity badge — only for High/Warn/Info tiles */}
        {severity && (
          <div className="mt-1">
            <SeverityBadge severity={severity} />
          </div>
        )}
      </CardContent>
      {/* Footer: ProvenanceHover shows harvest source on cursor-enter */}
      <CardFooter className="pt-0">
        <p className="text-xs text-muted-foreground">
          <ProvenanceHover k={provenanceKey}>{footerLabel}</ProvenanceHover>
        </p>
      </CardFooter>
    </Card>
  );
}

// ── Overview component ────────────────────────────────────────────────────────

export function Overview() {
  // Memoize params — a new object reference every render causes an infinite
  // refetch loop (per AppKit useAnalyticsQuery docs).
  const cfg = useRegistryConfig();
  const kpiParams = useMemo(() => withRegistry(cfg, {}), [cfg]);
  const registryParams = useMemo(() => withRegistry(cfg, {}) ?? {}, [cfg]);

  const {
    data: kpiData,
    loading: kpiLoading,
    error: kpiError,
  } = useAnalyticsQuery('kpis', kpiParams, {
    autoStart: !!kpiParams,
  });

  // The kpis query returns exactly one aggregate row.
  const kpi = kpiData?.[0];

  return (
    <div className="w-full min-w-0 space-y-6">
      {/* ── KPI row ─────────────────────────────────────────────────────── */}

      {/* Loading state — five skeleton cards matching the expected tile shape */}
      {kpiLoading && (
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-4">
          {KPI_SKELETON_KEYS.map((key) => (
            <Card key={key}>
              <CardHeader className="flex flex-row items-center justify-between pb-2 space-y-0">
                <Skeleton className="h-4 w-24" />
                <Skeleton className="size-4" />
              </CardHeader>
              <CardContent>
                <Skeleton className="h-8 w-16" />
              </CardContent>
              <CardFooter className="pt-0">
                <Skeleton className="h-3 w-32" />
              </CardFooter>
            </Card>
          ))}
        </div>
      )}

      {/* Error state */}
      {!kpiLoading && kpiError && (
        <Alert variant="destructive">
          <AlertTitle>Failed to load KPIs</AlertTitle>
          <AlertDescription>{kpiError}</AlertDescription>
        </Alert>
      )}

      {/* Empty state — aggregate query should always return 1 row, but guard anyway */}
      {!kpiLoading && !kpiError && kpiData != null && !kpiData.length && (
        <Empty>
          <EmptyHeader>
            <EmptyTitle>No KPI data</EmptyTitle>
            <EmptyDescription>
              The KPI query returned no results. Verify that the MRM registry
              is populated.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}

      {/* Data state — five metric tiles */}
      {!kpiLoading && !kpiError && kpi !== undefined && (
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-4">
          {/* Neutral tiles (no severity accent) */}
          <KpiTile
            label="Models Tracked"
            value={kpi.models_tracked}
            icon={Boxes}
            provenanceKey="kpi_models_tracked"
            footerLabel="mrm_scorecard"
          />
          <KpiTile
            label="Models with Gaps"
            value={kpi.models_with_gaps}
            icon={ShieldAlert}
            provenanceKey="kpi_models_with_gaps"
            footerLabel="mrm_scorecard"
          />
          {/* Severity tiles — accented with semantic tokens + severity badge */}
          <KpiTile
            label="High Gaps"
            value={kpi.high}
            accentColor="var(--destructive)"
            icon={AlertTriangle}
            provenanceKey="kpi_high"
            footerLabel="gap_findings"
            severity="high"
          />
          <KpiTile
            label="Warn Gaps"
            value={kpi.warn}
            accentColor="var(--warning)"
            icon={AlertTriangle}
            provenanceKey="kpi_warn"
            footerLabel="gap_findings"
            severity="warn"
          />
          <KpiTile
            label="Info Gaps"
            value={kpi.info}
            accentColor="var(--muted-foreground)"
            icon={InfoIcon}
            provenanceKey="kpi_info"
            footerLabel="gap_findings"
            severity="info"
          />
        </div>
      )}

      {/* ── Chart row: severity distribution + dimension breakdown ────────── */}
      {/*
       * Two charts side-by-side (stacking to single column on narrow viewports):
       *  Left  — DonutChart: HOW SEVERE are the gaps? (model-level rollup)
       *  Right — BarChart:   WHAT KIND of gaps exist? (individual gap findings)
       */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">

        {/* Severity distribution */}
        <Card>
          <CardHeader>
            <CardTitle>
              <ProvenanceHover k="severity_chart">Gaps by Severity</ProvenanceHover>
            </CardTitle>
          </CardHeader>
          <CardContent>
            {cfg && (
              <DonutChart
                queryKey="gaps_by_severity"
                parameters={registryParams}
                xKey="severity"
                yKey="n"
                colorPalette="categorical"
                innerRadius={60}
                height={220}
              />
            )}
          </CardContent>
        </Card>

        {/* Dimension (gap type) breakdown */}
        <Card>
          <CardHeader>
            <CardTitle>
              <ProvenanceHover k="gap_findings">Gaps by E-23 Dimension</ProvenanceHover>
            </CardTitle>
          </CardHeader>
          <CardContent>
            {/*
             * Horizontal BarChart — dimension names are long; horizontal bars
             * read left-to-right making count comparison easy. Sorted by count
             * DESC in the query so the biggest gaps read top-to-bottom.
             * xKey = category axis (dimension label), yKey = value axis (count).
             */}
            {cfg && (
              <BarChart
                queryKey="gaps_by_dimension"
                parameters={registryParams}
                xKey="dimension_label"
                yKey="n"
                colorPalette="categorical"
                orientation="horizontal"
                height={220}
              />
            )}
          </CardContent>
        </Card>

      </div>

      {/* ── Model Scorecard table ────────────────────────────────────────── */}
      {/*
       * DataTable handles loading / error / empty states automatically.
       * No `columns` prop — columns are auto-generated from the data schema.
       * transform is used to:
       *   - render max_severity as a severity-coloured Badge
       *   - normalise dimensions (may be comma-separated) for readability
       *
       * RULING B (hang fix): DO NOT change the transform/cacheRows/scorecardRowCache
       * body or switch to full-control (columns) mode — the WeakMap cache prevents
       * TanStack's auto-reset re-render loop.
       */}
      <Card>
        <CardHeader>
          <CardTitle>
            <ProvenanceHover k="scorecard">Model Scorecard</ProvenanceHover>
          </CardTitle>
        </CardHeader>
        <CardContent>
          {/* Full-control (children) mode — no transform prop so useAnalyticsQuery's
              referentially stable data array goes straight to useReactTable.
              Custom cell renderers provide the SeverityBadge without stringification. */}
          {cfg && (
            <DataTable
              queryKey="scorecard"
              parameters={registryParams}
              pageSize={25}
              pageSizeOptions={[10, 25, 50]}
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
                        const r = row.original as Record<string, unknown>;
                        return (
                          <TableRow key={row.id}>
                            <TableCell className="font-mono text-xs">{cell(r.model_key)}</TableCell>
                            <TableCell>{cell(r.use_case)}</TableCell>
                            <TableCell>{cell(r.model_type)}</TableCell>
                            <TableCell>{cell(r.registration_status)}</TableCell>
                            <TableCell>{cell(r.endpoint_name, '—')}</TableCell>
                            <TableCell>{cell(r.gap_count, '0')}</TableCell>
                            <TableCell><SeverityBadge severity={cell(r.max_severity)} /></TableCell>
                            <TableCell>{r.dimensions != null ? cell(r.dimensions).replace(/,\s*/g, ', ') : '—'}</TableCell>
                          </TableRow>
                        );
                      })}
                    </TableBody>
                  </Table>
                </div>
              )}
            </DataTable>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

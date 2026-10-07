/**
 * E23Coverage — OSFI E-23 coverage and gap analysis view for the MRM Registry app.
 *
 * Static view (no queries). Shows:
 *  1. "What we cover" — table of E-23 dimensions the platform automates.
 *  2. "Not yet automated" — honest-gaps table for requirements outside platform scope.
 *
 * All content sourced from guidelines.tsx (single source of truth).
 */

import type { JSX } from "react";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Badge,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@databricks/appkit-ui/react";
import { ShieldAlert } from "lucide-react";
import { COVERAGE_ROWS, GAP_ROWS } from "@/guidelines";

export function E23Coverage(): JSX.Element {
  return (
    <div className="w-full min-w-0 space-y-8">
      {/* ── Section 1: What we cover ──────────────────────────────────────── */}
      <section className="space-y-3">
        <h2 className="text-xl font-semibold text-foreground">What we cover</h2>
        <p className="text-sm text-muted-foreground">
          The following E-23 evidence dimensions are automated by the MRM
          harvester pipeline and surfaced in this registry.
        </p>
        <div className="rounded-md border border-border overflow-x-auto">
          <Table style={{ tableLayout: 'auto', width: '100%' }}>
            <TableHeader>
              <TableRow>
                <TableHead className="px-3 py-2" style={{ minWidth: '90px', width: '90px' }}>Section</TableHead>
                <TableHead className="px-3 py-2" style={{ minWidth: '140px', width: '16%' }}>Principle</TableHead>
                <TableHead className="px-3 py-2" style={{ minWidth: '180px' }}>What we surface</TableHead>
                <TableHead className="px-3 py-2" style={{ minWidth: '180px' }}>Data origin</TableHead>
                <TableHead className="px-3 py-2" style={{ minWidth: '180px' }}>Harvest mechanism</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {COVERAGE_ROWS.map((row, idx) => (
                <TableRow
                  key={row.dimension_key}
                  className={idx % 2 === 0 ? "bg-muted/30" : undefined}
                >
                  <TableCell className="px-3 py-3 align-top">
                    <Badge variant="outline" className="font-mono text-xs whitespace-nowrap">
                      {row.e23_section}
                    </Badge>
                  </TableCell>
                  <TableCell className="px-3 py-3 align-top text-sm font-medium" style={{ whiteSpace: 'normal', wordBreak: 'normal', overflowWrap: 'break-word' }}>
                    {row.e23_principle}
                  </TableCell>
                  <TableCell className="px-3 py-3 align-top text-sm text-muted-foreground" style={{ whiteSpace: 'normal', wordBreak: 'normal', overflowWrap: 'break-word' }}>
                    {row.what_we_surface}
                  </TableCell>
                  <TableCell className="px-3 py-3 align-top text-xs text-muted-foreground" style={{ whiteSpace: 'normal', wordBreak: 'normal', overflowWrap: 'break-word' }}>
                    {row.data_origin}
                  </TableCell>
                  <TableCell className="px-3 py-3 align-top text-xs text-muted-foreground" style={{ whiteSpace: 'normal', wordBreak: 'normal', overflowWrap: 'break-word' }}>
                    {row.harvest_mechanism}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </section>

      {/* ── Section 2: Not yet automated ─────────────────────────────────── */}
      <section className="space-y-3">
        <h2 className="text-xl font-semibold text-foreground">
          Not yet automated
        </h2>
        <Alert variant="destructive">
          <ShieldAlert className="size-4" />
          <AlertTitle>Honest gaps — policy controls outside platform scope</AlertTitle>
          <AlertDescription>
            The following E-23 requirements cannot be fully automated by the
            harvester pipeline. They require human judgment, governance
            processes, or integration with a GRC/document-management system.
            These are not platform bugs — they reflect the inherent limits of
            platform automation for regulatory controls that depend on people
            and policy.
          </AlertDescription>
        </Alert>
        <div className="rounded-md border border-border overflow-x-auto">
          <Table style={{ tableLayout: 'auto', width: '100%' }}>
            <TableHeader>
              <TableRow>
                <TableHead className="px-3 py-2" style={{ minWidth: '90px', width: '90px' }}>Section</TableHead>
                <TableHead className="px-3 py-2" style={{ minWidth: '160px', width: '20%' }}>Principle</TableHead>
                <TableHead className="px-3 py-2">Why not automated</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {GAP_ROWS.map((row, idx) => (
                <TableRow
                  key={row.e23_section}
                  className={idx % 2 === 0 ? "bg-muted/30" : undefined}
                >
                  <TableCell className="px-3 py-3 align-top">
                    <Badge variant="outline" className="font-mono text-xs whitespace-nowrap">
                      {row.e23_section}
                    </Badge>
                  </TableCell>
                  <TableCell className="px-3 py-3 align-top text-sm font-medium" style={{ whiteSpace: 'normal', wordBreak: 'normal', overflowWrap: 'break-word' }}>
                    {row.e23_principle}
                  </TableCell>
                  <TableCell className="px-3 py-3 align-top text-sm text-muted-foreground" style={{ whiteSpace: 'normal', wordBreak: 'normal', overflowWrap: 'break-word' }}>
                    {row.why_not_automated}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </section>
    </div>
  );
}

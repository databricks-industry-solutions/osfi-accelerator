/**
 * ProvenanceHover — reusable data-provenance affordance for the MRM
 * Registry app.
 *
 * Wraps any label in a HoverCard trigger (dashed underline + ⓘ icon)
 * and shows a structured popover with the source system, the concrete
 * source object, and how the MRM harvester pulled the value.
 *
 * Usage:
 *   <ProvenanceHover k="kpi_high">High-Risk Models</ProvenanceHover>
 *
 * If the key is not found in PROVENANCE the children are rendered as-is
 * (defensive; no throw).
 *
 * Styling uses semantic CSS tokens only — no hardcoded hex. The HoverCard
 * primitive from @databricks/appkit-ui requires no provider.
 */

import type { JSX } from "react";
import type { ReactNode } from "react";
import {
  Badge,
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
  Separator,
} from "@databricks/appkit-ui/react";
import { BookOpen, Info } from "lucide-react";
import { PROVENANCE } from "./provenance";

export function ProvenanceHover({
  k,
  children,
}: {
  k: string;
  children: ReactNode;
}): JSX.Element {
  const entry = PROVENANCE[k];

  // Defensive: if the key is not registered, render children without decoration.
  if (!entry) {
    return <>{children}</>;
  }

  return (
    <HoverCard openDelay={300} closeDelay={150}>
      <HoverCardTrigger asChild>
        {/* Inline span: dashed underline + cursor-help signal provenance available.
            The Info icon provides a secondary visual cue at small sizes.
            All colours use semantic tokens so the affordance is theme-aware. */}
        <span className="inline-flex items-center gap-1 cursor-help border-b border-dashed border-muted-foreground">
          {children}
          <Info className="size-3 text-muted-foreground shrink-0" />
        </span>
      </HoverCardTrigger>

      <HoverCardContent className="w-72 space-y-2 p-3">
        {/* Source system — bold heading */}
        <p className="text-sm font-semibold text-foreground">
          {entry.sourceSystem}
        </p>
        {/* Source object — monospaced and muted for technical precision */}
        <p className="text-xs font-mono text-muted-foreground leading-snug">
          {entry.sourceObject}
        </p>
        {/* How harvested — plain prose explanation */}
        <p className="text-xs text-muted-foreground leading-snug">
          {entry.howHarvested}
        </p>

        {/* E-23 guideline reference — only when present */}
        {entry.guideline && (
          <>
            <Separator className="my-2" />
            <div className="space-y-1">
              <div className="flex items-center gap-1.5">
                <BookOpen className="size-3 text-muted-foreground shrink-0" />
                <Badge variant="outline" className="text-xs px-1.5 py-0">
                  OSFI E-23 {entry.guideline.section}
                </Badge>
              </div>
              <p className="text-xs text-muted-foreground leading-snug">
                {entry.guideline.description}
              </p>
            </div>
          </>
        )}
      </HoverCardContent>
    </HoverCard>
  );
}

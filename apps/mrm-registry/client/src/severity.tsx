/**
 * Severity helpers — shared across Overview and ModelDetail.
 *
 * Severity is a CATEGORICAL scale (info < warn < high).  All colours are
 * expressed as semantic CSS tokens from the AppKit-UI stylesheet (OKLCH values
 * defined in @databricks/appkit-ui/dist/styles.css) — never raw hex or
 * Tailwind palette utilities, which break dark-mode.
 */

import { Badge } from '@databricks/appkit-ui/react';

export type SeverityKey = 'high' | 'warn' | 'info';

export interface SeverityStyle {
  /** CSS value for the accent / badge background */
  bg: string;
  /** CSS value for text drawn on top of bg */
  fg: string;
  /** Human label shown in the badge */
  label: string;
}

const SEVERITY_STYLES: Record<SeverityKey, SeverityStyle> = {
  high: {
    bg: 'var(--destructive)',
    fg: 'var(--destructive-foreground)',
    label: 'High',
  },
  warn: {
    bg: 'var(--warning)',
    fg: 'var(--warning-foreground)',
    label: 'Warn',
  },
  info: {
    // --muted-foreground is the semantic token for neutral/info severity.
    // Use --muted (background) + --muted-foreground (text) so the badge
    // stays legible in both light and dark mode.
    bg: 'var(--muted)',
    fg: 'var(--muted-foreground)',
    label: 'Info',
  },
};

function normalizeSeverity(raw: string | null | undefined): SeverityKey {
  const s = (raw ?? '').toLowerCase();
  if (s === 'high') return 'high';
  if (s === 'warn') return 'warn';
  return 'info';
}

function getSeverityStyle(raw: string | null | undefined): SeverityStyle {
  return SEVERITY_STYLES[normalizeSeverity(raw)];
}

/** Severity-coloured badge rendered from a raw severity string value. */
export function SeverityBadge({
  severity,
}: {
  severity: string | null | undefined;
}) {
  const style = getSeverityStyle(severity);
  return (
    <Badge style={{ backgroundColor: style.bg, color: style.fg }}>
      {style.label}
    </Badge>
  );
}

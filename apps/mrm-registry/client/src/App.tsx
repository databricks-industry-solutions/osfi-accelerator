/**
 * App — root component for the MRM Registry app.
 *
 * Shell layout (left Sidebar):
 *  - Left sidebar with collapsible="icon" and three nav items:
 *      • Overview  — scorecard KPIs, severity chart, model scorecard table
 *      • Model     — per-model drill-down (inventory, gaps, lineage, monitoring)
 *      • Ask MRM   — embedded Genie AI assistant with five AI-trust patterns
 *  - SidebarInset with an "MRM Registry" h1 heading (asserted by smoke test)
 *    and a SidebarTrigger.
 *
 * Nav item labels and default active key ("overview") are asserted by
 * tests/smoke.spec.ts; do not rename without updating that file.
 */

import { useState } from 'react';
import type { ComponentType, CSSProperties } from 'react';
import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarGroupContent,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarTrigger,
} from '@databricks/appkit-ui/react';
import { LayoutDashboard, Database, MessagesSquare, BookOpen, Sun, Moon } from 'lucide-react';
import { useTheme } from 'next-themes';
import { Overview } from './views/Overview';
import { ModelDetail } from './views/ModelDetail';
import { AskMrm } from './views/AskMrm';
import { E23Coverage } from './views/E23Coverage';

type NavKey = 'overview' | 'model' | 'ask-mrm' | 'e23';

const NAV_ITEMS: {
  key: NavKey;
  label: string;
  icon: ComponentType<{ className?: string }>;
}[] = [
  { key: 'overview', label: 'Overview', icon: LayoutDashboard },
  { key: 'model',    label: 'Model',    icon: Database },
  { key: 'ask-mrm', label: 'Ask MRM',  icon: MessagesSquare },
  { key: 'e23',      label: 'E-23',     icon: BookOpen },
];

export default function App() {
  const [active, setActive] = useState<NavKey>('overview');
  const { resolvedTheme, setTheme } = useTheme();

  return (
    <SidebarProvider style={{ '--sidebar-width': '14rem' } as CSSProperties} className="max-w-full overflow-x-hidden">
      <Sidebar collapsible="icon">
        {/* ── Sidebar header — app brand mark ──────────────────────────────── */}
        <SidebarHeader>
          <span className="px-2 py-3 text-sm font-semibold text-sidebar-foreground truncate">
            MRM Registry
          </span>
        </SidebarHeader>

        {/* ── Navigation items ─────────────────────────────────────────────── */}
        <SidebarContent>
          <SidebarGroup>
            <SidebarGroupContent>
              <SidebarMenu>
                {NAV_ITEMS.map(({ key, label, icon: Icon }) => (
                  <SidebarMenuItem key={key}>
                    {/* tooltip is shown in icon-collapsed mode automatically */}
                    <SidebarMenuButton
                      isActive={active === key}
                      tooltip={label}
                      onClick={() => setActive(key)}
                    >
                      <Icon className="size-4" />
                      <span>{label}</span>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        </SidebarContent>
      </Sidebar>

      {/* ── Main content inset ─────────────────────────────────────────────── */}
      {/* min-w-0 lets the inset shrink below its content width when the
          sidebar is expanded, preventing the content from overflowing. */}
      <SidebarInset className="min-w-0">
        {/* Heading text "MRM Registry" is asserted by tests/smoke.spec.ts.   */}
        <header className="flex h-12 items-center gap-2 border-b px-4">
          <SidebarTrigger className="-ml-1" />
          <h1 className="text-lg font-semibold text-foreground">MRM Registry</h1>
          <button
            onClick={() => setTheme(resolvedTheme === 'dark' ? 'light' : 'dark')}
            className="ml-auto rounded-md p-2 text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
            aria-label="Toggle light/dark mode"
          >
            {resolvedTheme === 'dark' ? <Sun className="size-4" /> : <Moon className="size-4" />}
          </button>
        </header>

        <main className="p-4 md:p-6 w-full min-w-0 overflow-x-hidden">
          {active === 'overview' && <Overview />}
          {active === 'model'    && <ModelDetail />}
          {active === 'ask-mrm' && <AskMrm />}
          {active === 'e23'     && <E23Coverage />}
        </main>
      </SidebarInset>
    </SidebarProvider>
  );
}

/**
 * Smoke tests for the MRM Registry app.
 *
 * ⚠️  MANUAL E2E — requires a running deployed (or local dev) app instance.
 *     These tests are NOT run by `npm test` or `databricks apps validate`.
 *     They are excluded from vitest (see vitest.config.ts).
 *
 * Setup (one-time): @playwright/test is intentionally NOT an app dependency —
 * the Databricks Apps build registry does not carry playwright-core, so adding
 * it breaks `databricks apps deploy`. Install it locally to run these:
 *   npm install --no-save @playwright/test && npx playwright install chromium
 *
 * Usage:
 *   # Against local dev server (npm run dev must be running):
 *   npm run test:e2e
 *
 *   # Against a deployed app:
 *   APP_URL=https://<workspace>/apps/mrm-registry npm run test:e2e
 *
 * These tests verify that the app heading, sidebar navigation items, and
 * Overview KPI tiles render correctly after loading.  They run against a live
 * local or deployed app instance via Playwright.
 *
 * The selectors below are derived from App.tsx and Overview.tsx:
 *  - Heading:          <h1>MRM Registry</h1>  (in SidebarInset header)
 *  - Sidebar nav:      SidebarMenuButton renders as <button>; labels are
 *                      "Overview" / "Model" / "Ask MRM"
 *  - KPI label:        "Models Tracked" (first tile in the KPI row)
 */

import { test, expect } from '@playwright/test';

test('MRM Registry overview loads with heading, sidebar nav, and KPI tile', async ({ page }) => {
  await page.goto('/');

  // ── App heading ────────────────────────────────────────────────────────────
  // Confirms the app shell rendered (not a blank / error page).
  await expect(
    page.getByRole('heading', { name: 'MRM Registry' })
  ).toBeVisible({ timeout: 30_000 });

  // ── Sidebar navigation buttons ─────────────────────────────────────────────
  // SidebarMenuButton renders as <button>.  All three nav items must be present.
  // default nav state 'overview' means Overview is active on load without any
  // user interaction.
  await expect(page.getByRole('button', { name: 'Overview' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Model' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Ask MRM' })).toBeVisible();

  // ── Overview KPI tile ──────────────────────────────────────────────────────
  // "Models Tracked" is the label of the first KpiTile rendered by Overview.tsx
  // once the `kpis` query resolves.  The kpis query is a single-row aggregate
  // (well under the 1 MB payload cap) so this assertion reliably confirms that
  // the analytics plugin executed a real query and the component rendered data.
  await expect(
    page.getByText('Models Tracked', { exact: true })
  ).toBeVisible({ timeout: 30_000 });
});

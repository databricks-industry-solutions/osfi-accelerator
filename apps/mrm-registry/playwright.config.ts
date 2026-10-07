/**
 * Playwright configuration for MRM Registry E2E smoke tests.
 *
 * These tests run against a LIVE deployed or local app instance — they are NOT
 * part of the default `npm test` / `databricks apps validate` path.
 *
 * Set APP_URL to the deployed app URL before running:
 *   APP_URL=https://<workspace>/apps/mrm-registry npx playwright test
 *
 * Or point at the local dev server (requires `npm run dev` to be running):
 *   npx playwright test  # defaults to http://localhost:8000
 */

import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  testMatch: ['**/*.spec.ts'],
  use: {
    baseURL: process.env.APP_URL ?? 'http://localhost:8000',
    headless: true,
  },
  // No retries on CI for smoke tests — a failure is a failure.
  retries: 0,
});

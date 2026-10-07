import { defineConfig } from 'vitest/config';
import path from 'node:path';

export default defineConfig({
  test: {
    passWithNoTests: true,
    globals: true,
    environment: 'node',
    // Playwright specs under tests/ run against a live app; vitest runs unit tests only.
    exclude: ['**/node_modules/**', '**/dist/**', '**/.databricks/**', 'tests/**'],
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './client/src'),
    },
  },
});

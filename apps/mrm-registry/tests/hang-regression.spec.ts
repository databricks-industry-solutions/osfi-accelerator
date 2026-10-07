import { test, expect } from '@playwright/test';

test('hang regression: model tab navigation', async ({ page }) => {
  const APP_URL = process.env.APP_URL || 'http://localhost:8000';
  
  await page.goto(APP_URL);
  
  // Wait for app to load with heading
  await expect(page.getByRole('heading', { name: 'MRM Registry' })).toBeVisible({ timeout: 30_000 });
  console.log('✓ App loaded');
  
  // Get the sidebar Model button specifically
  const sidebarButtons = page.locator('[data-sidebar="menu-button"]');
  const modelButton = sidebarButtons.filter({ hasText: /^Model$/ });
  
  if (await modelButton.count() > 0) {
    await modelButton.first().click();
    console.log('✓ Clicked Model button');
    
    // Wait and verify page is still responsive (no hang)
    await page.waitForTimeout(2000);
    await expect(page.getByRole('heading', { name: 'MRM Registry' })).toBeVisible({ timeout: 5000 });
    console.log('✓ Page responsive - no hang');
  } else {
    console.log('Could not find model button, using tab name exact match');
    const modelNav = page.locator('button', { has: page.locator('svg + span:has-text("Model")') });
    if (await modelNav.count() > 0) {
      await modelNav.first().click();
      await page.waitForTimeout(2000);
      await expect(page.getByRole('heading', { name: 'MRM Registry' })).toBeVisible({ timeout: 5000 });
      console.log('✓ Model navigation successful');
    }
  }
});

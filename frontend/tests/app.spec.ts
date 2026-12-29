import { test, expect } from '@playwright/test';

test('app shell renders Simulation Mode badge and navigation links', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByText(/Simulation Mode/i)).toBeVisible();
  await expect(page.getByRole('link', { name: 'Call Simulator' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Test Lab' })).toBeVisible();
});

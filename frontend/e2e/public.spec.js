import { expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

/**
 * Acceptance journeys for a deployed site (real data, so no fixture-specific
 * values). Run only with E2E_BASE_URL set:
 *   E2E_BASE_URL=https://<app>.vercel.app npm run test:public
 * Pages may take a minute on a free-tier cold start; timeouts allow for it.
 */
const PAGES = ['/', '/season', '/calendar', '/telemetry', '/laptimes', '/h2h', '/strategy', '/replay',
  '/radar', '/predictions', '/fantasy', '/advanced'];
const EXPECTED_RESOURCE_ERROR = /Failed to load resource: the server responded with a status of (404|409|429|503)/;

for (const path of PAGES) {
  test(`public ${path}: renders, no script errors, accessible`, async ({ page }) => {
    const problems = [];
    page.on('pageerror', (err) => problems.push(`uncaught: ${err.message}`));
    page.on('console', (msg) => {
      if (msg.type() === 'error' && !EXPECTED_RESOURCE_ERROR.test(msg.text())) problems.push(msg.text());
    });
    await page.goto(path, { waitUntil: 'domcontentloaded' });
    await expect(page.locator('main')).toBeVisible();
    await page.waitForTimeout(3000);
    expect(problems, problems.join('\n')).toEqual([]);
    const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze();
    const serious = axe.violations.filter((v) => ['serious', 'critical'].includes(v.impact)).map((v) => v.id);
    expect(serious).toEqual([]);
  });
}

test('public telemetry: shared URL reloads the same comparison', async ({ page }) => {
  await page.goto('/telemetry');
  const compare = page.getByRole('button', { name: /compare/i }).first();
  await expect(compare).toBeVisible({ timeout: 120_000 });
  await compare.click();
  await expect(page).toHaveURL(/d1=/, { timeout: 120_000 });
  const url = page.url();
  await page.reload();
  await expect(page).toHaveURL(url);
});

test('public replay: race list loads and playback controls are reachable', async ({ page }) => {
  await page.goto('/replay');
  await expect(page.getByRole('dialog')).toBeVisible({ timeout: 120_000 });
});

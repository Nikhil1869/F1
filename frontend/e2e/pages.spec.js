import { expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

/**
 * Every major page on desktop, tablet and mobile, against the fixture API:
 * - no uncaught exceptions, no Content-Security-Policy violations and no
 *   console errors other than the browser's own "Failed to load resource"
 *   line for an API answer the page is expected to explain (404/503);
 * - no serious or critical WCAG 2.1 A/AA violations (axe-core);
 * - no horizontal page scrolling on narrow screens.
 */
const PAGES = [
  ['/', 'Dashboard'],
  ['/calendar', 'Calendar'],
  ['/season', 'Season standings'],
  ['/telemetry', 'Telemetry'],
  ['/laptimes', 'Lap times'],
  ['/h2h', 'Head to head'],
  ['/strategy', 'Strategy'],
  ['/replay', 'Race replay'],
  ['/radar', 'Radar'],
  ['/predictions', 'Predictions'],
  ['/fantasy', 'Fantasy'],
  ['/advanced', 'Model card'],
  ['/engineer', 'AI engineer'],
  ['/login', 'Accounts'],
  ['/this-page-does-not-exist', 'Not found'],
];

const EXPECTED_RESOURCE_ERROR = /Failed to load resource: the server responded with a status of (404|409|503)/;

for (const [path, name] of PAGES) {
  test(`${name} (${path}) renders without errors and passes accessibility checks`, async ({ page }, testInfo) => {
    const problems = [];
    page.on('pageerror', (err) => problems.push(`uncaught: ${err.message}`));
    page.on('console', (msg) => {
      if (msg.type() !== 'error') return;
      const text = msg.text();
      if (EXPECTED_RESOURCE_ERROR.test(text)) return;
      problems.push(`console: ${text}`);
    });

    await page.goto(path, { waitUntil: 'domcontentloaded' });
    await expect(page.locator('main')).toBeVisible();
    await page.waitForTimeout(1500); // let data requests settle

    expect(problems, problems.join('\n')).toEqual([]);

    const axe = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
      .analyze();
    const serious = axe.violations.filter((v) => ['serious', 'critical'].includes(v.impact));
    const report = serious.map((v) => `${v.id} (${v.impact}): ${v.nodes.slice(0, 3).map((n) => n.target.join(' ')).join(' | ')}`);
    expect(serious, report.join('\n')).toEqual([]);

    if (testInfo.project.name !== 'desktop') {
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow, 'page scrolls horizontally on this viewport').toBeLessThanOrEqual(1);
    }
  });
}

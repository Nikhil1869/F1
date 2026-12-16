// Explicit local live check. Prepare each listed cache first to avoid upstream bursts.
import { chromium, expect } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { performance } from 'node:perf_hooks';

const cases = [
  [2024, 'Italian', 53, 'LEC'],
  [2024, 'Chinese', 56, 'VER'],
  [2023, 'Bahrain', 57, 'VER'],
  [2022, 'Bahrain', 57, 'LEC'],
  [2024, 'Bahrain', 57, 'VER'],
  [2024, 'Monaco', 78, 'LEC'],
  [2025, 'Abu Dhabi', 58, 'VER'],
];
await mkdir('../docs/screenshots', { recursive: true });
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.setDefaultTimeout(45000);
const errors = [];
page.on('pageerror', (error) => errors.push(error.message));
page.on('console', (message) => {
  if (message.type() === 'error') errors.push(message.text().slice(0, 180));
});
const base = 'http://127.0.0.1:3000';
try {
  for (const [year, race, laps, winner] of cases) {
    try {
      await page.goto(base + '/replay', { waitUntil: 'domcontentloaded' });
      await page.locator('#replay-season').selectOption(String(year));
      const event = page.getByRole('dialog').getByRole('button').filter({ hasText: race }).first();
      await event.waitFor();
      const start = performance.now();
      await event.click();
      const slider = page.getByLabel('Replay position');
      await slider.waitFor();
      const canvas = page.locator('canvas');
      await expect(canvas).toHaveAttribute('aria-label', /lap 1 of /);
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
      const firstPaint = Math.round(performance.now() - start);
      await expect(page.getByText(/Loading \d+\/\d+/)).toHaveCount(0, { timeout: 60000 });
      const last = Number(await slider.getAttribute('max'));
      await slider.fill(String(last - 1));
      await page.getByRole('button', { name: 'Play', exact: true }).click();
      await expect(page.getByText('Final classification')).toBeVisible({ timeout: 15000 });
      await expect(canvas).toHaveAttribute('aria-label', new RegExp('lap ' + laps + '.*Leader: ' + winner));
      console.log('finish', year, race, laps, winner, 'frames', last + 1, 'first paint ms', firstPaint);
      if (race === 'Italian') {
        await slider.fill(String(Math.floor(last / 2)));
        await page.waitForTimeout(700);
        await page.screenshot({ path: '../docs/screenshots/replay.png' });
      }
    } catch (error) {
      console.error(year, race, error.message.slice(0, 460));
      process.exitCode = 1;
    }
  }
  await page.goto(base);
  await page.getByText('Race winner', { exact: true }).waitFor({ timeout: 125000 });
  await page.waitForTimeout(1600);
  await page.screenshot({ path: '../docs/screenshots/dashboard.png', fullPage: true });
} finally {
  console.log('Browser errors', errors);
  if (errors.length) process.exitCode = 1;
  await browser.close();
}

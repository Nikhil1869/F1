// Run against the local production app after preparing the archive.
import { chromium, expect } from '@playwright/test';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const archive = process.env.F1LAB_PRECOMPUTED_DIR;
const read = async (name) => JSON.parse(await readFile(archive
  ? join(archive, 'lap_replays', name + '.json')
  : new URL('../../precomputed/lap_replays/' + name + '.json', import.meta.url), 'utf8'));
const base = process.env.REPLAY_TEST_URL || 'http://127.0.0.1:3000';
const browser = await chromium.launch();
const page = await browser.newPage({ reducedMotion: 'reduce', viewport: { width: 1440, height: 940 } });
const errors = [];
page.on('pageerror', (e) => errors.push(e.message));
page.on('response', (response) => {
  if (response.status() >= 400 && response.url().includes('/api/replay/')) {
    errors.push(response.status() + ' ' + response.url());
  }
});
let total = 0;
let measured = 0;
let current;
try {
  await page.goto(new URL('/replay', base).href, { waitUntil: 'domcontentloaded' });
  const dialog = page.getByRole('dialog');
  const slider = page.getByLabel('Replay position');
  const canvas = page.locator('canvas');
  const play = page.getByRole('button', { name: 'Play', exact: true });
  const counts = [19, 19, 21, 20, 21, 21, 17, 22, 22, 22, 24, 24, 23];
  for (const [i, count] of counts.entries()) {
    const year = 2014 + i;
    if (process.argv.length > 2 && !process.argv.slice(2).includes(String(year))) continue;
    const events = await read(year);
    expect(events).toHaveLength(count);
    await page.locator('#replay-season').selectOption(String(year));
    for (const { round, totalLaps, name } of events) {
      current = year + '-' + round;
      const data = await read(current);
      const winner = Object.keys(data.drivers).find((code) => data.drivers[code].position === 1);
      const event = dialog.getByRole('button').filter({ hasText: 'R' + round + ' ·' });
      await expect(event).toContainText(name);
      const telemetry = (await event.innerText()).includes('Full telemetry replay');
      await event.click();
      await slider.waitFor({ timeout: 45000 });
      await expect(canvas).toHaveAttribute('aria-label', /lap 1 of /);
      await expect(page.getByText(/Loading \d+\/\d+/)).toHaveCount(0, { timeout: 60000 });
      if (telemetry) measured++;
      else await expect(page.getByText('Historical timing replay · estimated car positions')).toBeVisible();
      const last = Number(await slider.getAttribute('max'));
      expect(last).toBeGreaterThan(1);
      if (round === 1) {
        await play.click();
        await expect(slider).not.toHaveValue('0');
        await page.getByRole('button', { name: 'Pause', exact: true }).click();
        await page.getByRole('button', { name: 'Restart', exact: true }).click();
        await expect(slider).toHaveValue('0');
      }
      await slider.fill(String(Math.floor(last / 2)));
      await expect(canvas).not.toHaveAttribute('aria-label', /Leader: unknown/);
      await slider.fill(String(last - 1));
      await play.click();
      await expect(page.getByText('Final classification')).toBeVisible({ timeout: 10000 });
      await expect(canvas).toHaveAttribute('aria-label', new RegExp('lap ' + totalLaps + ' of ' + totalLaps + '.*Leader: ' + winner));
      await expect(play).toBeVisible();
      await page.getByRole('button', { name: /Back$/ }).click();
      expect(errors).toEqual([]);
      total++;
      await delay(350);
    }
    console.log(year, count, 'passed, total', total, 'including', measured, 'telemetry');
  }
  expect(total).toBeGreaterThan(0);
} catch (error) {
  console.error(current, errors, (await page.locator('body').innerText()).slice(0, 400));
  throw error;
} finally {
  await browser.close();
}

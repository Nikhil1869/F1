import { expect, test } from '@playwright/test';

const mobile = (testInfo) => testInfo.project.name === 'mobile';

test('register, bookmark a race, remove the bookmark and sign out', async ({ page }) => {
  await page.goto('/login');
  await page.getByRole('button', { name: /Register/ }).click();
  await page.locator('#login-username').fill('demo' + Date.now());
  await page.locator('#login-password').fill('test-' + Date.now());
  await page.getByRole('button', { name: /Create Account/ }).click();
  await expect(page).toHaveURL('/');
  await page.goto('/replay');
  await page.locator('#replay-season').selectOption('2025');
  await page.getByRole('button', { name: /Alpha/ }).click();
  await page.getByRole('button', { name: 'Bookmark race' }).click();
  await expect(page.getByRole('button', { name: 'Remove bookmark' })).toBeVisible();
  await page.reload();
  await page.locator('#replay-season').selectOption('2025');
  await expect(page.getByText(/Saved races.*Alpha/)).toBeVisible();
  await page.getByRole('button', { name: /Alpha/ }).click();
  await page.getByRole('button', { name: 'Remove bookmark' }).click();
  await expect(page.getByRole('button', { name: 'Bookmark race' })).toBeVisible();
  await page.goto('/login');
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.locator('#login-username')).toBeVisible();
});

test('source a historical podium without an AI provider', async ({ page }) => {
  await page.goto('/engineer');
  await page.getByRole('button', { name: 'Who won 2023 round 1?' }).click();
  await page.getByRole('button', { name: 'Send', exact: true }).click();
  await expect(page.getByText(/P1 VER, P2 PER, P3 ALO/)).toBeVisible();
  await expect(page.getByText(/F1DB · Grand Prix/)).toBeVisible();
});

async function openNav(page, testInfo) {
  if (mobile(testInfo)) await page.getByRole('button', { name: 'Open menu' }).click();
}

test('home page loads with navigation, latest race and disclaimer', async ({ page }, testInfo) => {
  await page.goto('/');
  await expect(page.getByText(/unofficial fan project/i)).toBeVisible();
  await expect(page.getByText(/Latest completed Grand Prix/i)).toBeVisible();
  await openNav(page, testInfo);
  await expect(page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: /Telemetry/ }).first()).toBeVisible();
});

test('skip link moves keyboard focus to main content', async ({ page }, testInfo) => {
  test.skip(mobile(testInfo), 'keyboard journey runs on desktop');
  await page.goto('/');
  await page.keyboard.press('Tab');
  const skip = page.getByRole('link', { name: 'Skip to content' });
  await expect(skip).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/#main$/);
});

test('season standings load for a selected season, including sprint points', async ({ page }) => {
  await page.goto('/season');
  await page.getByLabel('Season:').selectOption('2025');
  await expect(page.getByText(/sprint\(s\) included/)).toBeVisible();
  // Fresh data reads 'Historical data'; a repeat request is served from cache.
  await expect(page.getByText(/^(Historical data|Cached)$/).first()).toBeVisible();
});

test('provider outage shows a clear notice and retry recovers', async ({ page }) => {
  let fail = true;
  await page.route('**/api/season/standings**', (route) => (fail
    ? route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'Provider down' }) })
    : route.continue()));
  await page.goto('/season');
  // Next.js also renders a role="alert" route announcer, so filter by text.
  const alert = page.getByRole('alert').filter({ hasText: 'Data provider unavailable' });
  await expect(alert).toBeVisible();
  fail = false;
  await alert.getByRole('button', { name: 'Try again' }).click();
  await expect(page.getByText(/sprint\(s\) included/)).toBeVisible();
});

test('driver comparison: choose two drivers and compare', async ({ page }) => {
  await page.goto('/h2h');
  const selects = page.locator('select');
  await selects.first().selectOption('2025');
  await expect(selects.nth(1).locator('option')).not.toHaveCount(0);
  await page.getByRole('button', { name: /compare/i }).click();
  await expect(page.getByText(/Grand Prix results only/i)).toBeVisible();
});

test('telemetry lab: dependent selectors, compare, shareable URL', async ({ page }) => {
  await page.goto('/telemetry');
  const gp = page.getByLabel('Grand Prix');
  await expect(gp.locator('option')).toHaveCount(2);
  await expect(page.getByLabel('Session')).toHaveValue('Q');
  await expect(page.getByLabel('Driver A')).toHaveValue('VER');
  await expect(page.getByLabel('Driver B')).toHaveValue('LEC');

  // Change session (sprint weekend → Sprint Qualifying is offered)
  await expect(page.getByLabel('Session').locator('option', { hasText: 'Sprint Qualifying' })).toHaveCount(1);

  await page.getByRole('button', { name: 'Compare laps' }).click();
  await expect(page.getByText('Gap along the lap (s)')).toBeVisible();
  await expect(page).toHaveURL(/year=\d{4}&round=2&session=Q&d1=VER&d2=LEC/);

  // Reloading the shared URL restores the comparison
  await page.reload();
  await expect(page.getByText('Gap along the lap (s)')).toBeVisible();
  await expect(page.getByLabel('Driver B')).toHaveValue('LEC');
});

test('race replay: load a race, play and pause, running order shows OUT and PIT states', async ({ page }) => {
  await page.goto('/replay');
  await page.getByRole('combobox').first().selectOption('2025');
  await page.getByRole('button', { name: /Alpha/ }).click();
  const canvas = page.getByRole('img', { name: /Track map/ });
  await expect(canvas).toBeVisible({ timeout: 30_000 });
  const play = page.getByRole('button', { name: 'Play' });
  await play.click();
  await expect(page.getByRole('button', { name: 'Pause' })).toBeVisible();
  await page.getByRole('button', { name: 'Pause' }).click();
  await page.getByLabel('Replay position').fill('220');
  await expect(page.getByText('OUT', { exact: true })).toBeVisible();
  await page.getByLabel('Replay position').fill('84');
  await expect(page.getByText('PIT', { exact: true })).toBeVisible();
  await expect(page.getByText('About this replay data')).toBeVisible();
});

test('mobile menu opens and closes', async ({ page }, testInfo) => {
  test.skip(!mobile(testInfo), 'mobile only');
  await page.goto('/');
  const toggle = page.getByRole('button', { name: 'Open menu' });
  await toggle.click();
  await expect(page.getByRole('button', { name: 'Close menu' })).toHaveAttribute('aria-expanded', 'true');
  await page.locator('#mobile-menu').getByRole('link', { name: /Calendar/ }).click();
  await expect(page).toHaveURL(/\/calendar$/);
});

test('predictions explain when no trained model is installed', async ({ page }) => {
  // The fixture API ships without a model artifact — the page must say so
  // instead of showing invented numbers.
  await page.goto('/predictions');
  await expect(page.getByRole('alert').filter({ hasText: 'Prediction model not available yet' })).toBeVisible();
  await expect(page.getByText('%')).toHaveCount(0);
});

test('API calls go through the website proxy, which the API can verify', async ({ page, request }, testInfo) => {
  test.skip(mobile(testInfo), 'server-side check, once is enough');
  await page.goto('/');
  const viaSite = await page.evaluate(async () => (await fetch('/api/version')).json());
  expect(viaSite.viaTrustedProxy).toBe(true);
  // Calling the API directly (bypassing the website) is not trusted, and a
  // visitor cannot smuggle a secret through the website either.
  const direct = await request.get('http://127.0.0.1:5055/api/version', { headers: { 'X-Origin-Secret': 'guess' } });
  expect((await direct.json()).viaTrustedProxy).toBe(false);
  const smuggled = await page.evaluate(async () => (await fetch('/api/version', { headers: { 'X-Origin-Secret': 'guess' } })).json());
  expect(smuggled.viaTrustedProxy).toBe(true); // overwritten by the server with the real secret
});
test('analyze a race, toggle a driver and change races', async ({ page }) => {
  await page.goto('/laptimes');
  const race = page.getByLabel(/Race:/);
  await expect(race).toHaveValue('2');
  await page.getByRole('button', { name: /Analyze/ }).click();
  await expect(page.getByRole('heading', { name: /Fastest Laps/ })).toBeVisible();
  const driver = page.getByRole('button', { name: 'NOR', exact: true });
  await expect(driver).toHaveAttribute('aria-pressed', 'true');
  await driver.click();
  await expect(driver).toHaveAttribute('aria-pressed', 'false');
  await race.selectOption('1');
  await expect(page.getByRole('heading', { name: /Fastest Laps/ })).toHaveCount(0);
});


test('calendar: a newer season can load while the first request is pending', async ({ page }) => {
  let release;
  const pending = new Promise((resolve) => { release = resolve; });
  const initial = String(new Date().getUTCFullYear());
  const selected = initial === '2025' ? '2024' : '2025';
  await page.route('**/api/calendar/season?*', async (route) => {
    if (new URL(route.request().url()).searchParams.get('year') !== initial) {
      await route.continue();
      return;
    }
    await pending;
    await route.fulfill({ status: 503, json: { error: 'Stale calendar request' } });
  });
  try {
    await page.goto('/calendar');
    await expect(page.getByRole('button', { name: 'Loading…' })).toBeDisabled();
    await page.getByLabel('Season:').selectOption(selected);
    const newResponse = page.waitForResponse((response) =>
      response.url().includes('/api/calendar/season?') &&
      new URL(response.url()).searchParams.get('year') === selected);
    await page.getByRole('button', { name: 'Load calendar' }).click();
    expect((await newResponse).ok()).toBe(true);
    release();
    await expect(page.getByText('Stale calendar request')).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Load calendar' })).toBeEnabled();
  } finally {
    release();
  }
});

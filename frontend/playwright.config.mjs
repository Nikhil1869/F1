import { defineConfig, devices } from '@playwright/test';

/**
 * Browser end-to-end tests against a deterministic fixture API
 * (scripts/e2e_server.py). They never call FastF1 or OpenF1.
 *
 * Run:  npm run test:e2e
 * Playwright makes its own production build in .next-e2e with /api pointed at
 * the fixture API, so it never depends on (or disturbs) the normal .next build.
 * E2E_SKIP_BUILD=1 reuses an existing .next-e2e build.
 * CHROME_PATH selects a locally installed Chrome; otherwise Playwright's
 * own browser is used (install with `npx playwright install chromium`).
 */
const python = process.env.E2E_PYTHON || 'python';
// E2E_BASE_URL runs the public acceptance journeys against a deployed site
// (no local servers); otherwise the fixture-backed suites run locally.
const publicTarget = process.env.E2E_BASE_URL;
const executablePath = process.env.CHROME_PATH || undefined;
const FIXTURE_API = 'http://127.0.0.1:5055';
// Exercises the production proxy path: Next.js adds it, the API checks it.
const ORIGIN_SECRET = 'e2e-origin-secret-'.padEnd(64, 'x');
const frontendCommand = process.env.E2E_DEV
  ? 'npx next dev -p 3100 -H 127.0.0.1'
  : process.env.E2E_SKIP_BUILD
  ? 'npx next start -p 3100 -H 127.0.0.1'
  : 'npx next build && npx next start -p 3100 -H 127.0.0.1';

export default defineConfig({
  testDir: './e2e',
  testMatch: publicTarget ? ['public.spec.js'] : ['journey.spec.js', 'pages.spec.js'],
  timeout: publicTarget ? 180_000 : 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: [['list']],
  use: {
    baseURL: publicTarget || 'http://127.0.0.1:3100',
    trace: 'retain-on-failure',
    launchOptions: executablePath ? { executablePath } : {},
  },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1366, height: 900 } } },
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
    ...(!publicTarget ? [{
      name: 'tablet', testMatch: 'pages.spec.js',
      use: { ...devices['Desktop Chrome'], viewport: { width: 820, height: 1180 }, hasTouch: true },
    }] : []),
  ],
  webServer: publicTarget ? undefined : [
    {
      command: `${python} ../scripts/e2e_server.py`,
      url: `${FIXTURE_API}/api/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: { ORIGIN_SECRET, TRUSTED_PROXY_COUNT: '1' },
    },
    {
      command: frontendCommand,
      url: 'http://127.0.0.1:3100',
      reuseExistingServer: false,
      timeout: 480_000,
      env: { BACKEND_URL: FIXTURE_API, NEXT_DIST_DIR: '.next-e2e', NEXT_TELEMETRY_DISABLED: '1', ORIGIN_SECRET },
    },
  ],
});

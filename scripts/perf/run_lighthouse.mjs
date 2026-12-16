/**
 * Lighthouse on the production Next.js build served against the fixture API.
 *
 *   cd frontend && npm install --no-save lighthouse@12
 *   BACKEND_URL=http://127.0.0.1:5055 NEXT_DIST_DIR=.next-e2e npx next build
 *   (start scripts/e2e_server.py and `NEXT_DIST_DIR=.next-e2e npx next start -p 3100`)
 *   node ../scripts/perf/run_lighthouse.mjs [--runs 3]
 *
 * Writes docs/perf/lighthouse_<timestamp>.json with the median of each metric.
 * Numbers are lab measurements on this machine with Lighthouse's default
 * simulated throttling, not field data from real users.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const require = createRequire(path.join(process.cwd(), 'package.json'));
const lighthouse = (await import(require.resolve('lighthouse'))).default;
const chromeLauncher = await import(require.resolve('chrome-launcher'));

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = process.env.LH_BASE || 'http://127.0.0.1:3100';
const runs = Number(process.argv[process.argv.indexOf('--runs') + 1]) || 3;
const pages = ['/', '/season', '/calendar', '/telemetry', '/h2h', '/replay', '/predictions'];

const median = (xs) => { const s = [...xs].sort((a, b) => a - b); return s[Math.floor(s.length / 2)]; };

const chrome = await chromeLauncher.launch({
  chromePath: process.env.CHROME_PATH, chromeFlags: ['--headless=new', '--no-sandbox'],
});
const results = {};
try {
  for (const formFactor of ['mobile', 'desktop']) {
    for (const page of pages) {
      const samples = [];
      for (let i = 0; i < runs; i += 1) {
        const config = formFactor === 'desktop'
          ? (await import(require.resolve('lighthouse/core/config/desktop-config.js'))).default
          : undefined;
        const { lhr } = await lighthouse(`${BASE}${page}`, { port: chrome.port, output: 'json', logLevel: 'error' }, config);
        const a = lhr.audits;
        const scripts = (a['resource-summary']?.details?.items || []).find((it) => it.resourceType === 'script');
        samples.push({
          performance: Math.round(lhr.categories.performance.score * 100),
          accessibility: Math.round(lhr.categories.accessibility.score * 100),
          bestPractices: Math.round(lhr.categories['best-practices'].score * 100),
          seo: Math.round(lhr.categories.seo.score * 100),
          fcpMs: Math.round(a['first-contentful-paint'].numericValue),
          lcpMs: Math.round(a['largest-contentful-paint'].numericValue),
          tbtMs: Math.round(a['total-blocking-time'].numericValue),
          cls: Number(a['cumulative-layout-shift'].numericValue.toFixed(3)),
          scriptKb: scripts ? Math.round(scripts.transferSize / 1024) : null,
          failedA11y: Object.values(a).filter((x) => x.score === 0 && lhr.categories.accessibility.auditRefs.some((r) => r.id === x.id)).map((x) => x.id),
        });
      }
      const pick = (k) => median(samples.map((s) => s[k]));
      results[`${formFactor} ${page}`] = {
        runs, performance: pick('performance'), accessibility: pick('accessibility'),
        bestPractices: pick('bestPractices'), seo: pick('seo'), fcpMs: pick('fcpMs'), lcpMs: pick('lcpMs'),
        tbtMs: pick('tbtMs'), cls: pick('cls'), scriptKb: pick('scriptKb'),
        failedA11y: [...new Set(samples.flatMap((s) => s.failedA11y))],
      };
      console.log(formFactor, page, JSON.stringify(results[`${formFactor} ${page}`]));
    }
  }
} finally {
  await chrome.kill();
}
const out = path.join(ROOT, 'docs', 'perf', `lighthouse_${new Date().toISOString().slice(0, 16).replace(/[-:T]/g, '')}.json`);
fs.mkdirSync(path.dirname(out), { recursive: true });
fs.writeFileSync(out, JSON.stringify({ measuredAt: new Date().toISOString(), base: BASE,
  note: 'Lab data: Lighthouse defaults (mobile: simulated slow 4G + 4x CPU slowdown), fixture API.', results }, null, 2));
console.log('report:', out);

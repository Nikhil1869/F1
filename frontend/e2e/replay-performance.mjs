import { chromium, expect } from '@playwright/test';
const browser = await chromium.launch();
const base = process.env.REPLAY_TEST_URL || 'http://127.0.0.1:3000';
const tag = process.argv[2] || 'current';
try {
  for (const [variant, year, round] of [['telemetry','2024',5], ['historical','2014',1]]) {
    const startup = [];
    let frames, cadence;
    for (let trial = 0; trial < 3; trial++) {
      const page = await browser.newPage({ viewport:{width:1440,height:925}, reducedMotion:'no-preference' });
      await page.addInitScript(() => {
        const ctx = CanvasRenderingContext2D.prototype;
        const draw = ctx.clearRect;
        window.replayDraws = [];
        ctx.clearRect = function (...args) {
          if (this.canvas.isConnected && this.canvas.getAttribute('role') === 'img') {
            window.replayDraws.push(performance.now());
          }
          return draw.apply(this, args);
        };
      });
      await page.goto(new URL('/replay', base).href);
      await page.locator('#replay-season').selectOption(year);
      const choice = page.getByRole('button').filter({hasText: new RegExp('R' + round + ' ·')});
      await choice.waitFor();
      await choice.evaluate((button) => button.addEventListener('click', () => {
        window.measureStart = performance.now();
      }, { capture: true, once: true }));
      await choice.click();
      await page.waitForFunction(() => window.replayDraws.length > 0);
      startup.push(Math.round(await page.evaluate(() => window.replayDraws[0] - window.measureStart)));
      if (trial === 1) {
        await page.getByText(/Loading [0-9]+\//).waitFor({state:'hidden'});
        const slider = page.getByLabel('Replay position');
        await slider.fill(String(Math.floor(Number(await slider.getAttribute('max'))/4)));
        await page.getByRole('button', {name:'Play',exact:true}).click();
        await page.waitForTimeout(400);
        const times = await page.evaluate(async () => {
          window.replayDraws = [];
          await new Promise(resolve => setTimeout(resolve,2500));
          return window.replayDraws;
        });
        frames = times.length / 2.5;
        const sorted = times.slice(1).map((x,i)=>x-times[i]).sort((a,b)=>a-b);
        cadence = sorted[Math.max(0, Math.ceil(sorted.length*.95)-1)]?.toFixed(1) ?? null;
        await page.getByRole('button', {name:'Pause',exact:true}).click();
        await expect(page.getByRole('img',{name:/Track map for/})).toBeVisible();
      }
      await page.close();
    }
    console.log(JSON.stringify({tag,variant,firstCanvasMs:startup,canvasDrawHz:frames,drawGapP95ms:cadence}));
  }
} finally { await browser.close(); }

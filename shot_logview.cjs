const { chromium } = require('playwright');
const OUT = 'D:/AI/tools/pmdocker/work/logview';
const URL = process.env.LV_URL || 'http://127.0.0.1:8093/';

(async () => {
  const browser = await chromium.launch();
  const shots = [
    { name: 'desktop', w: 1440, h: 900 },
    { name: 'mobile', w: 390, h: 844 },
  ];
  for (const s of shots) {
    const page = await browser.newPage({ viewport: { width: s.w, height: s.h }, deviceScaleFactor: 2 });
    const errs = [];
    page.on('pageerror', e => errs.push(String(e)));
    await page.goto(URL, { waitUntil: 'load' });
    await page.waitForTimeout(2600);

    const rowsAll = await page.locator('.row').count();
    // 时序断言：从上到下时间必须非递减（曾因按行号排序导致时间倒跳）
    const order = await page.evaluate(() => {
      const ts = [...document.querySelectorAll('.row .t')].map(e => e.textContent.trim());
      let bad = 0, first = null;
      for (let i = 1; i < ts.length; i++) if (ts[i] < ts[i - 1]) { bad++; if (!first) first = `${ts[i - 1]} -> ${ts[i]}`; }
      return { n: ts.length, bad, first, head: ts.slice(0, 2), tail: ts.slice(-2) };
    });
    await page.screenshot({ path: `${OUT}/shot-${s.name}.png` });

    // 功能验证：点侧栏「斗破」，行数必须变少且全部是斗破
    let filtered = null;
    const drawer = s.w < 760;
    if (drawer) { await page.locator('#menu').click(); await page.waitForTimeout(400); }
    const doupo = page.locator('aside .item', { hasText: '斗破' }).first();
    if (await doupo.count()) {
      await doupo.click();
      await page.waitForTimeout(500);
      const n = await page.locator('.row').count();
      const bizOk = await page.evaluate(() => {
        const bz = [...document.querySelectorAll('.row .bz')].map(e => e.textContent.trim());
        return bz.length ? bz.every(t => t === '斗破') : null;
      });
      filtered = { rows: n, allDoupo: bizOk };
      await page.screenshot({ path: `${OUT}/shot-${s.name}-filter.png` });
      await doupo.click(); // 取消
      await page.waitForTimeout(300);
      if (drawer) { await page.locator('#menu').click(); await page.waitForTimeout(300); }
    }

    // 功能验证：点「报错」级别按钮，剩余行必须全是 ERROR
    let errOnly = null;
    const chip = page.locator('#lvbar button.lv', { hasText: '报错' }).first();
    if (await chip.count()) {
      await chip.click();
      await page.waitForTimeout(500);
      const n = await page.locator('.row').count();
      const ok = await page.evaluate(() => {
        const lv = [...document.querySelectorAll('.row .lv-tag')].map(e => e.textContent.trim());
        return lv.length ? lv.every(t => t === 'ERROR') : null;
      });
      errOnly = { rows: n, allError: ok };
      await page.screenshot({ path: `${OUT}/shot-${s.name}-error.png` });
      await chip.click();
    }

    console.log(JSON.stringify({ vp: s.name, rowsAll, timeOrder: order, filtered, errOnly, jsErrors: errs }, null, 0));
    await page.close();
  }
  await browser.close();
})();

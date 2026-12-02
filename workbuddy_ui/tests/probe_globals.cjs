const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1400, height: 900 } })).newPage();
  await p.goto('http://127.0.0.1:8900/conversation/20835792454192821', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(8000);
  const info = await p.evaluate(() => {
    const keys = Object.keys(window);
    const cand = keys.filter(k => /adapter|agent|store|wb|genie|__/i.test(k));
    const detail = {};
    for (const k of cand) {
      try {
        const v = window[k];
        const t = typeof v;
        if (t === 'object' && v) detail[k] = Object.keys(v).slice(0, 12).join(',');
        else detail[k] = t + ':' + String(v).slice(0, 40);
      } catch (e) { detail[k] = 'ERR'; }
    }
    return { total: keys.length, cand, detail };
  });
  console.log(JSON.stringify(info, null, 1).slice(0, 3000));
  await b.close();
})();

const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1400, height: 900 } })).newPage();
  await p.goto('http://127.0.0.1:8900/conversation/20835792454192821', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(8000);
  const out = await p.evaluate(() => {
    const pick = (sel) => {
      const el = document.querySelector(sel);
      if (!el) return null;
      const clone = el.cloneNode(true);
      clone.querySelectorAll('*').forEach(n => { n.removeAttribute('style'); });
      return clone.outerHTML.replace(/\s+/g, ' ').slice(0, 2200);
    };
    return {
      list: pick('.cr-message-list'),
      content: pick('.cr-message-list__content'),
      crClasses: Array.from(new Set(Array.from(document.querySelectorAll('[class^="cr-"], [class*=" cr-"]')).map(e => e.className.toString()))).slice(0, 40),
    };
  });
  console.log('--- cr-* classes ---');
  (out.crClasses || []).forEach(c => console.log(' ', c.slice(0, 140)));
  console.log('\n--- .cr-message-list__content ---\n', out.content || '(none)');
  await b.close();
})();

const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const errors = [];
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text().slice(0, 160)); });
  page.on('pageerror', e => errors.push('PAGEERR ' + String(e).slice(0, 160)));

  await page.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(6000);

  const countItems = () => page.evaluate(() => {
    const c = document.querySelector('.conversation-list-content');
    if (!c) return { found: false };
    // conversation rows are anchors/divs with text > 0; count leaf-ish rows
    const rows = Array.from(c.querySelectorAll('a,button,[role="button"],[data-conversation-id],[class*="conversation-item"]'));
    const seen = new Set();
    let n = 0;
    for (const r of rows) {
      const t = (r.innerText || '').trim();
      if (!t || t.length < 1) continue;
      if (/查看更多|最近/.test(t) && t.length < 10) continue;
      const key = r.getBoundingClientRect().top;
      if (seen.has(key)) continue;
      seen.add(key); n++;
    }
    const btn = Array.from(c.querySelectorAll('button,a,div,span')).find(el => /查看更多/.test(el.innerText || '') && (el.innerText || '').length < 20);
    return { found: true, rowCount: n, hasMoreBtn: !!btn, moreText: btn ? btn.innerText.trim() : '' };
  });

  const before = await countItems();
  console.log('BEFORE click:', JSON.stringify(before));

  // click 查看更多
  const clicked = await page.evaluate(() => {
    const c = document.querySelector('.conversation-list-content');
    if (!c) return 'no-container';
    const el = Array.from(c.querySelectorAll('button,a,div,span')).find(e => /查看更多/.test(e.innerText || '') && (e.innerText || '').length < 20);
    if (!el) return 'no-btn';
    el.click();
    return 'clicked:' + el.tagName + ':' + el.innerText.trim();
  });
  console.log('CLICK:', clicked);

  await page.waitForTimeout(3500);
  const after = await countItems();
  console.log('AFTER click:', JSON.stringify(after));

  const netAfter = await page.evaluate(() => performance.getEntriesByType('resource').map(e => e.name).filter(u => /conversation/i.test(u) && /console/.test(u)));
  console.log('CONV-API calls seen:', netAfter.length);
  netAfter.slice(-6).forEach(u => console.log('  ', u.replace('http://127.0.0.1:8900', '').slice(0, 120)));

  console.log('CONSOLE ERRORS:', errors.length ? errors.slice(0, 6) : 'none');
  await browser.close();
})().catch(e => { console.error('ERR', e); process.exit(1); });

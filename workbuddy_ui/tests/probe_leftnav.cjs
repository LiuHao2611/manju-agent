const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const net = [];
  page.on('response', async (resp) => {
    const url = resp.url();
    if (/conversation|recent|space|project|session\/list|artifact/i.test(url)) {
      let n = -1, keys = '';
      try {
        const ct = resp.headers()['content-type'] || '';
        if (ct.includes('json')) {
          const j = await resp.json();
          const d = j.data || j;
          const arr = (d && (d.conversations || d.items || d.list || d.records)) || [];
          if (Array.isArray(arr)) { n = arr.length; }
          keys = Object.keys(d || {}).slice(0, 12).join(',');
        }
      } catch (e) {}
      net.push({ status: resp.status(), url: url.replace('http://127.0.0.1:8900', ''), arrLen: n, keys });
    }
  });

  await page.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(6000);

  // Dump left sidebar text lines
  const leftText = await page.evaluate(() => {
    // leftmost ~230px column
    const all = Array.from(document.querySelectorAll('div,aside,nav,section'));
    const cand = all.filter(el => {
      const r = el.getBoundingClientRect();
      return r.left < 40 && r.width > 120 && r.width < 320 && r.height > 300;
    }).sort((a, b) => (a.getBoundingClientRect().width - b.getBoundingClientRect().width));
    const el = cand[0] || document.body;
    return { cls: el.className ? String(el.className).slice(0, 80) : '', text: (el.innerText || '').slice(0, 1500) };
  });

  console.log('=== LEFT SIDEBAR (cls=' + leftText.cls + ') ===');
  console.log(leftText.text);

  console.log('\n=== NETWORK (conversation-ish) ===');
  net.forEach(x => console.log(`${x.status} arrLen=${x.arrLen} keys=[${x.keys}] ${x.url.slice(0, 110)}`));

  await browser.close();
})().catch(e => { console.error('ERR', e); process.exit(1); });

/** 打开一条历史会话，抓它拉取历史所用的 HTTP 请求与响应体。 */
const path = require('path');
const fs = require('fs');
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

const TARGET = process.argv[2] || '20835792454192821';

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await (await browser.newContext({ viewport: { width: 1400, height: 900 } })).newPage();
  const hits = [];
  page.on('response', async (res) => {
    const u = res.url();
    if (!/127\.0\.0\.1:8900/.test(u)) return;
    if (/\.(js|css|png|woff2?|svg|ico|map)$/.test(u)) return;
    if (/\/_acp\//.test(u)) return;
    let body = '';
    try {
      const ct = res.headers()['content-type'] || '';
      if (/json|text\/plain/.test(ct)) body = (await res.text()).slice(0, 500);
    } catch (e) { body = '<unreadable>'; }
    hits.push({ t: Date.now(), status: res.status(), method: res.request().method(), url: u.slice(0, 200), body: body.replace(/\s+/g, ' ') });
  });

  await page.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(6000);
  const t0 = Date.now();
  const ok = await page.evaluate((t) => {
    const el = document.querySelector(`[data-conversation-id="${t}"]`);
    if (!el) return false;
    el.scrollIntoView();
    el.click();
    return true;
  }, TARGET);
  console.log('打开会话', TARGET, ok);
  await page.waitForTimeout(12000);

  const dom = await page.evaluate(() => ({
    empty: (document.body.innerText || '').includes('暂无对话记录'),
    tail: (document.body.innerText || '').slice(-300),
  }));
  console.log('DOM:', JSON.stringify(dom));

  const after = hits.filter(h => h.t >= t0);
  console.log('\n=== 打开会话后的请求 %d 条 ===', after.length);
  after.forEach(h => {
    console.log(`[${((h.t - t0) / 1000).toFixed(1)}s] ${h.status} ${h.method} ${h.url}`);
    if (h.body) console.log('    ', h.body.slice(0, 300));
  });
  fs.writeFileSync(path.join(__dirname, 'ui_hist_req.txt'),
    after.map(h => `${h.status} ${h.method} ${h.url}\n    ${h.body}`).join('\n'), 'utf8');
  await browser.close();
})();

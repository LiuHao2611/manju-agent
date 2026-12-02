/**
 * 抓「历史/会话」相关的 HTTP 交互：URL + 状态码 + 响应体片段，
 * 定位前端为何判定 history 为空（empty-history hold）。
 */
const path = require('path');
const fs = require('fs');
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

const URL = 'http://127.0.0.1:8900/';
const PROMPT = '用一句话说明什么是流式输出。' + Date.now();

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  const hits = [];
  const KEY = /(conversation|history|netdrive|cloudagent|download|session|acp)/i;

  page.on('response', async (res) => {
    const u = res.url();
    if (!KEY.test(u) || /\.(js|css|png|woff2?|svg|ico)/.test(u)) return;
    let body = '';
    try {
      const ct = res.headers()['content-type'] || '';
      if (/json|text/.test(ct)) body = (await res.text()).slice(0, 400);
    } catch (e) { body = '<unreadable>'; }
    hits.push({ t: Date.now(), status: res.status(), method: res.request().method(), url: u.slice(0, 220), body: body.replace(/\s+/g, ' ') });
  });

  await page.goto(URL, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(6000);

  const editors = await page.$$('[contenteditable="true"]');
  let target = null;
  for (const el of editors) {
    const box = await el.boundingBox();
    if (box && box.width > 200) { target = el; break; }
  }
  if (!target) { console.log('NO_COMPOSER'); await browser.close(); return; }
  const t0 = Date.now();
  await target.click();
  await page.keyboard.insertText(PROMPT);
  await page.waitForTimeout(300);
  await page.keyboard.press('Enter');
  await page.waitForTimeout(20000);

  fs.writeFileSync(path.join(__dirname, 'ui_http.txt'),
    hits.map(h => `[${((h.t - t0) / 1000).toFixed(1)}s] ${h.status} ${h.method} ${h.url}\n    ${h.body}`).join('\n'), 'utf8');
  console.log('命中请求数:', hits.length);
  hits.forEach(h => {
    console.log(`[${((h.t - t0) / 1000).toFixed(1)}s] ${h.status} ${h.method} ${h.url}`);
    if (h.body) console.log('    ', h.body.slice(0, 260));
  });
  await browser.close();
})();

/**
 * 打开会话时的全量网络探针：记录每个请求的状态/失败原因，定位 connect 前的阻塞点。
 * 用法：node tests/probe_net.cjs [cid] [秒]
 */
const path = require('path');
const fs = require('fs');
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

const CID = process.argv[2] || '20835792454192821';
const SEC = parseInt(process.argv[3] || '20', 10);

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await (await browser.newContext({ viewport: { width: 1400, height: 900 } })).newPage();
  const rows = [];
  const t0 = Date.now();
  const st = () => ((Date.now() - t0) / 1000).toFixed(1) + 's';

  page.on('request', r => {
    const u = r.url();
    if (/\.(js|css|png|jpe?g|svg|ico|woff2?|map)(\?|$)/.test(u)) return;
    rows.push({ t: st(), kind: 'REQ', m: r.method(), u: u.replace('http://127.0.0.1:8900', ''), s: '' });
  });
  page.on('response', async res => {
    const u = res.url();
    if (/\.(js|css|png|jpe?g|svg|ico|woff2?|map)(\?|$)/.test(u)) return;
    let body = '';
    try {
      const ct = res.headers()['content-type'] || '';
      if (/json|text\/plain/.test(ct) && !/event-stream/.test(ct)) body = (await res.text()).slice(0, 240);
    } catch { body = '<unreadable>'; }
    rows.push({ t: st(), kind: 'RES', m: '', u: u.replace('http://127.0.0.1:8900', ''), s: res.status(), body: body.replace(/\s+/g, ' ') });
  });
  page.on('requestfailed', r => {
    rows.push({ t: st(), kind: 'FAIL', m: r.method(), u: r.url().replace('http://127.0.0.1:8900', ''), s: r.failure()?.errorText || '' });
  });

  await page.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(SEC * 1000);

  const dom = await page.evaluate(() => ({
    empty: (document.body.innerText || '').includes('暂无对话记录'),
    tail: (document.body.innerText || '').slice(-200).replace(/\n+/g, ' | '),
  }));
  console.log('DOM:', JSON.stringify(dom));

  const keep = rows.filter(r => !/^\/_acp\//.test(r.u));
  console.log('\n=== 非 ACP 请求 %d 条 ===', keep.length);
  keep.forEach(r => {
    if (r.kind === 'REQ') return; // 只打响应，避免重复
    console.log(`[${r.t}] ${r.kind} ${r.s} ${r.m} ${r.u}`);
    if (r.body) console.log('     ', r.body.slice(0, 200));
  });
  fs.writeFileSync(path.join(__dirname, 'ui_net.txt'), JSON.stringify(rows, null, 1), 'utf8');
  await browser.close();
})();

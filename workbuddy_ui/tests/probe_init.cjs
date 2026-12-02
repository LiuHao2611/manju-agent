/** 诊断 Cloud initialize timed out：抓取 /_acp POST 的响应体 / 状态 / 控制台报错。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const fs = require('fs');
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  const rows = [];
  const logs = [];
  const t0 = Date.now();
  const ts = () => ((Date.now() - t0) / 1000).toFixed(1) + 's';

  p.on('console', m => logs.push(ts() + ' ' + m.type() + ': ' + m.text().slice(0, 400)));
  p.on('pageerror', e => logs.push(ts() + ' PAGEERROR: ' + String(e).slice(0, 400)));

  p.on('request', r => {
    if (r.url().includes('/_acp/')) {
      rows.push({ t: ts(), kind: 'REQ', m: r.method(), body: (r.postData() || '').slice(0, 200), rid: undefined });
    }
  });
  p.on('response', async r => {
    const u = r.url();
    if (u.includes('/_acp/')) {
      let body = '';
      if (r.request().method() === 'POST') {
        try { body = (await r.text()).slice(0, 300); } catch (e) { body = '<unreadable>'; }
      }
      rows.push({ t: ts(), kind: 'RES', m: r.request().method(), status: r.status(), ct: r.headers()['content-type'], body });
    }
  });
  p.on('requestfailed', r => {
    if (r.url().includes('/_acp/')) rows.push({ t: ts(), kind: 'FAIL', m: r.method(), err: (r.failure() || {}).errorText });
  });

  const CID = process.argv[2] || '20835792457087965';
  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(25000);

  const out = [];
  out.push('=== /_acp 网络 ===');
  for (const r of rows) {
    if (r.kind === 'REQ') out.push(`${r.t} REQ ${r.m} ${r.body}`);
    else if (r.kind === 'RES') out.push(`${r.t} RES ${r.m} status=${r.status} ct=${r.ct} body=${r.body}`);
    else out.push(`${r.t} FAIL ${r.m} ${r.err}`);
  }
  out.push('\n=== console ===');
  out.push(...logs.slice(0, 60));
  fs.writeFileSync('ui_init.txt', out.join('\n'), 'utf8');
  console.log(out.join('\n').slice(0, 8000));
  await b.close();
})();

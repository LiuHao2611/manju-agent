/** 验证 30s 是否卡在动态 import("./acp-Chn_in5q.js")：记录全部资源请求耗时。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const fs = require('fs');
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  const rows = [];
  const t0 = Date.now(); const ts = () => ((Date.now() - t0) / 1000).toFixed(1) + 's';
  p.on('request', r => { const u = r.url(); if (/acp|chunk|\.js(\?|$)/i.test(u)) rows.push(`${ts()} REQ ${u.split('/').pop().slice(0, 60)}`); });
  p.on('response', r => { const u = r.url(); if (/acp/i.test(u)) rows.push(`${ts()} RES ${r.status()} ${u.split('/').pop().slice(0, 60)}`); });
  p.on('requestfailed', r => { const u = r.url(); if (/acp/i.test(u)) rows.push(`${ts()} FAIL ${u.split('/').pop().slice(0, 60)} ${(r.failure() || {}).errorText}`); });
  p.on('console', m => { const t = m.text(); if (/acp|chunk|import|module/i.test(t)) rows.push(`${ts()} CONSOLE ${m.type()} ${t.slice(0, 200)}`); });

  await p.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(6000);
  const ed = await p.$('[contenteditable="true"]');
  await ed.click();
  await p.keyboard.type('用大约100字解释瑞利散射。' + Date.now().toString(36), { delay: 6 });
  await p.waitForTimeout(300);
  await p.keyboard.press('Enter');
  await p.waitForTimeout(45000);

  const res = await p.evaluate(() => performance.getEntriesByType('resource')
    .filter(e => /acp/i.test(e.name))
    .map(e => ({ n: e.name.split('/').pop(), start: Math.round(e.startTime), dur: Math.round(e.duration), size: e.transferSize, init: e.initiatorType })));
  fs.writeFileSync('ui_chunk.txt', rows.join('\n') + '\n=== resource timing ===\n' + JSON.stringify(res, null, 1), 'utf8');
  console.log(rows.join('\n'));
  console.log('=== resource timing ===');
  console.log(JSON.stringify(res, null, 1));
  await b.close();
})();

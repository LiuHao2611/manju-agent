/** 包装 window.fetch 记录 /_acp 调用的发起时刻与响应时刻，定位 initialize 的 30s 阻塞点。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const fs = require('fs');
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  const out = [];
  p.on('console', m => { const t = m.text(); if (t.startsWith('WBFETCH')) out.push(t); });

  await p.addInitScript(() => {
    const orig = window.fetch.bind(window);
    window.fetch = function (input, init) {
      const url = (typeof input === 'string') ? input : (input && input.url) || '';
      if (url.indexOf('/_acp/') < 0) return orig(input, init);
      const m = (init && init.method) || 'GET';
      const t0 = performance.now();
      let hdrs = 'n/a';
      try { const h0 = (init && init.headers) || {}; hdrs = JSON.stringify(typeof h0.forEach === 'function' ? (() => { const o = {}; h0.forEach((v, k) => { o[k] = v; }); return o; })() : h0); } catch (e) { }
      console.log('WBFETCH call ' + m + ' t=' + t0.toFixed(0) + ' hdrs=' + hdrs.slice(0, 300) + ' body=' + String((init && init.body) || '').slice(0, 80)
        + '\nWBFETCH stack ' + (new Error().stack || '').split('\n').slice(1, 7).map(s => s.trim()).join(' << '));
      const pr = orig(input, init);
      pr.then(r => console.log('WBFETCH headers ' + m + ' t=' + performance.now().toFixed(0) + ' dt=' + (performance.now() - t0).toFixed(0) + ' status=' + r.status
        + ' ct=' + r.headers.get('content-type') + ' connId=' + r.headers.get('Acp-Connection-Id') + ' hdrs=' + JSON.stringify([...r.headers.keys()])),
        e => console.log('WBFETCH rejected ' + m + ' t=' + performance.now().toFixed(0) + ' dt=' + (performance.now() - t0).toFixed(0) + ' err=' + String(e).slice(0, 120)));
      return pr;
    };
    window.__wbFetchWrapped = true;
  });

  await p.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(6000);
  console.log('wrapped=', await p.evaluate(() => window.__wbFetchWrapped === true));
  const ed = await p.$('[contenteditable="true"]');
  if (!ed) { console.log('NO COMPOSER'); await b.close(); return; }
  await ed.click();
  const text = '用大约100字解释瑞利散射。' + Date.now().toString(36);
  await p.keyboard.type(text, { delay: 6 });
  await p.waitForTimeout(300);
  await p.keyboard.press('Enter');
  console.log('ENTER sent');
  await p.waitForTimeout(50000);
  fs.writeFileSync('ui_fetch.txt', out.join('\n'), 'utf8');
  console.log(out.join('\n'));
  await b.close();
})();

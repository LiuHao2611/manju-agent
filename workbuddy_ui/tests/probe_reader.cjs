/** 判定阻塞点：记录 SSE 响应 getReader() 的调用时刻（即 transport 走到 lt.ok/Acp-Connection-Id 之后的时刻）。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const fs = require('fs');
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  const out = [];
  p.on('console', m => { const t = m.text(); if (t.startsWith('WB')) out.push(t); });

  await p.addInitScript(() => {
    const g0 = ReadableStream.prototype.getReader;
    ReadableStream.prototype.getReader = function (...a) {
      try {
        const ct = '';
        console.log('WB getReader t=' + performance.now().toFixed(0) + ' locked=' + this.locked + '\nWB   stack ' + (new Error().stack || '').split('\n').slice(1, 5).map(s => s.trim()).join(' << '));
      } catch (e) { }
      return g0.apply(this, a);
    };
    const orig = window.fetch.bind(window);
    window.fetch = function (input, init) {
      const url = (typeof input === 'string') ? input : (input && input.url) || '';
      const m = (init && init.method) || 'GET';
      const t0 = performance.now();
      console.log('WB call ' + m + ' ' + (url.indexOf('/_acp/') >= 0 ? 'ACP' : url.slice(-40)) + ' t=' + t0.toFixed(0));
      const pr = orig(input, init);
      pr.then(r => console.log('WB resp ' + m + ' t=' + performance.now().toFixed(0) + ' status=' + r.status),
        e => console.log('WB rej ' + m + ' t=' + performance.now().toFixed(0) + ' ' + String(e).slice(0, 80)));
      return pr;
    };
  });

  await p.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(6000);
  const ed = await p.$('[contenteditable="true"]');
  await ed.click();
  await p.keyboard.type('用大约100字解释瑞利散射。' + Date.now().toString(36), { delay: 6 });
  await p.waitForTimeout(300);
  await p.keyboard.press('Enter');
  await p.waitForTimeout(45000);
  fs.writeFileSync('ui_reader.txt', out.join('\n'), 'utf8');
  console.log(out.filter(s => !s.startsWith('WB   stack')).join('\n'));
  console.log('\n--- getReader stacks ---');
  console.log(out.filter(s => s.startsWith('WB getReader')).join('\n'));
  await b.close();
})();

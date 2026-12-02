/** A/B：禁用 index.html 自带 reqlog fetch 补丁（预置 __reqlogInstalled），对比 SSE GET 后 initialize 的发起时刻。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const fs = require('fs');
const DISABLE = process.argv[2] === 'off';

async function run(disable) {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  const out = [];
  p.on('console', m => { const t = m.text(); if (t.startsWith('WB')) out.push(t); });
  await p.addInitScript((dis) => {
    if (dis) window.__reqlogInstalled = 1;
    const g0 = ReadableStream.prototype.getReader;
    ReadableStream.prototype.getReader = function (...a) {
      try { console.log('WB getReader t=' + performance.now().toFixed(0) + ' ' + (new Error().stack || '').split('\n').slice(1, 4).map(s => s.trim()).join(' << ').slice(0, 200)); } catch (e) { }
      return g0.apply(this, a);
    };
    const orig = window.fetch.bind(window);
    window.fetch = function (input, init) {
      const url = (typeof input === 'string') ? input : (input && input.url) || '';
      const m = (init && init.method) || 'GET';
      if (url.indexOf('/_acp/') >= 0) console.log('WB call ' + m + ' ACP t=' + performance.now().toFixed(0));
      const pr = orig(input, init);
      if (url.indexOf('/_acp/') >= 0) pr.then(r => console.log('WB inner-resp ' + m + ' t=' + performance.now().toFixed(0)), e => console.log('WB inner-rej ' + m + ' t=' + performance.now().toFixed(0)));
      return pr;
    };
  }, disable);

  await p.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(6000);
  const ed = await p.$('[contenteditable="true"]');
  await ed.click();
  await p.keyboard.type('用大约100字解释瑞利散射。' + Date.now().toString(36), { delay: 6 });
  await p.waitForTimeout(300);
  await p.keyboard.press('Enter');
  await p.waitForTimeout(45000);
  await b.close();
  return out;
}

(async () => {
  const a = await run(false);
  const b2 = await run(true);
  const filt = r => r.filter(s => /WB call|WB inner-resp|WB getReader.*main-BydZbC0/.test(s)).join('\n');
  const txt = '=== reqlog ON（默认）===\n' + filt(a) + '\n\n=== reqlog OFF ===\n' + filt(b2) + '\n';
  fs.writeFileSync('ui_ab.txt', txt, 'utf8');
  console.log(txt);
})();

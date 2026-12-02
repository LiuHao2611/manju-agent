/** 验证 live 触发：页面打开后通过 WriteFile RPC 新增文件 → 面板应在数秒内自动展开并列出文件。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const CID = process.argv[2] || '20835792587999111';
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1500, height: 950 } })).newPage();
  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(6000);
  const before = await p.evaluate(() => {
    const el = document.querySelector('.sidebar-next, .detail-panel-container');
    return { panel: el ? Math.round(el.getBoundingClientRect().width) : 0 };
  });
  console.log('before', JSON.stringify(before));

  const w = await p.evaluate(async (cid) => {
    const r = await fetch('/v2/agentos/links/runtimes/' + cid + '/filesystem.Filesystem/WriteFile', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: '/workspace/触发器验收.txt', content: 'hello trigger\n' })
    });
    return r.status + ' ' + (await r.text()).slice(0, 120);
  }, CID);
  console.log('write ->', w);

  for (let i = 0; i < 8; i++) {
    await p.waitForTimeout(1500);
    const s = await p.evaluate(() => {
      const el = document.querySelector('.sidebar-next, .detail-panel-container');
      return { w: el ? Math.round(el.getBoundingClientRect().width) : 0,
               has: el ? (el.textContent || '').includes('触发器验收') : false };
    });
    console.log('t+' + ((i + 1) * 1.5).toFixed(1) + 's', JSON.stringify(s));
    if (s.w > 120 && s.has) break;
  }
  await p.screenshot({ path: 'shot_live_trigger.png' });
  await b.close();
})();

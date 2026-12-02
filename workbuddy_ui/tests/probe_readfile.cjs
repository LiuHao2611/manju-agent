/** 抓「点开产物文件」时的真实请求/响应：确认官方前端到底调哪个方法、期望什么返回结构。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const CID = process.argv[2] || '20835792586250365';
const FILE = process.argv[3] || 'Coding行业商业模式演变分析.md';
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1500, height: 950 } })).newPage();
  const reqs = [];
  p.on('request', r => {
    const u = r.url();
    if (!/artifacts|filesystem|ReadFile|readFile|runtimes/i.test(u)) return;
    reqs.push({ PH: r.method() + ' ' + u.replace('http://127.0.0.1:8900', ''), body: (r.postData() || '').slice(0, 400) });
  });
  p.on('response', async r => {
    const u = r.url();
    if (!/artifacts|filesystem|ReadFile|readFile/i.test(u)) return;
    let t = ''; try { t = (await r.text()).slice(0, 500); } catch (e) { }
    reqs.push({ RS: r.status() + ' ' + u.replace('http://127.0.0.1:8900', ''), body: t });
  });
  p.on('console', m => { if (m.type() === 'error') reqs.push({ ERR: m.text().slice(0, 240) }); });
  p.on('pageerror', e => reqs.push({ PAGEERR: String(e).slice(0, 240) }));

  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  // 等面板自动出现并列出文件
  for (let i = 0; i < 14; i++) {
    await p.waitForTimeout(1500);
    const ok = await p.evaluate((f) => {
      const el = document.querySelector('.sidebar-next, .detail-panel-container');
      return !!el && (el.textContent || '').includes(f);
    }, FILE);
    if (ok) { console.log('panel listed at ' + ((i + 1) * 1.5) + 's'); break; }
  }
  reqs.length = 0; // 只保留"点击之后"的请求
  // 点击面板里的文件名
  const clicked = await p.evaluate((f) => {
    const el = document.querySelector('.sidebar-next, .detail-panel-container');
    if (!el) return 'no-panel';
    const nodes = [...el.querySelectorAll('*')].filter(n => (n.textContent || '').trim() === f);
    const t = nodes[nodes.length - 1];
    if (!t) return 'no-node';
    (t.closest('button,[role=button],[role=treeitem],li,div') || t).click();
    return 'clicked:' + t.tagName;
  }, FILE);
  console.log('click ->', clicked);
  await p.waitForTimeout(6000);

  const panel = await p.evaluate(() => {
    const el = document.querySelector('.sidebar-next, .detail-panel-container');
    return el ? (el.textContent || '').replace(/\s+/g, ' ').slice(0, 500) : '';
  });
  console.log('=== PANEL TEXT ===\n' + panel);
  console.log('=== REQUESTS/RESPONSES ===');
  for (const r of reqs) console.log(JSON.stringify(r));
  await p.screenshot({ path: 'shot_readfile_fail.png' });
  await b.close();
})();

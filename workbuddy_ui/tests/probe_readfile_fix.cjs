/** 验证「点开产物文件」走本地 /sbx/<cid>/files 端点（不再 502 e2b.dev）。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const CID = process.argv[2] || '20835792586250365';
const FILE = process.argv[3] || 'Coding行业商业模式演变分析.md';
(async () => {
  const b = await chromium.launch({ headless: true });
  const ctx = await b.newContext({ viewport: { width: 1500, height: 950 } });
  // 强制不走缓存，确保加载打过补丁的 bundle
  await ctx.route('**/*', async (route) => {
    const req = route.request();
    const h = { ...req.headers(), 'Cache-Control': 'no-cache' };
    await route.continue({ headers: h });
  });
  const p = await ctx.newPage();
  const reqs = [];
  p.on('request', r => {
    const u = r.url();
    if (!/sbx\/|e2b\.dev|filesystem|ReadFile|readFile|artifacts/i.test(u)) return;
    reqs.push({ PH: r.method() + ' ' + u.replace('http://127.0.0.1:8900', '') });
  });
  p.on('response', async r => {
    const u = r.url();
    if (!/sbx\/|e2b\.dev|filesystem|ReadFile|readFile|artifacts/i.test(u)) return;
    let t = ''; try { t = (await r.text()).slice(0, 200); } catch (e) {}
    reqs.push({ RS: r.status() + ' ' + u.replace('http://127.0.0.1:8900', '') + (t ? ' :: ' + t.replace(/\n/g, ' ') : '') });
  });
  p.on('console', m => { if (m.type() === 'error') reqs.push({ ERR: m.text().slice(0, 240) }); });
  p.on('pageerror', e => reqs.push({ PAGEERR: String(e).slice(0, 240) }));

  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  let listed = false;
  for (let i = 0; i < 16; i++) {
    await p.waitForTimeout(1500);
    listed = await p.evaluate((f) => {
      const el = document.querySelector('.sidebar-next, .detail-panel-container');
      return !!el && (el.textContent || '').includes(f);
    }, FILE);
    if (listed) { console.log('panel listed file at ' + ((i + 1) * 1.5) + 's'); break; }
  }
  if (!listed) console.log('WARN: file not listed in panel');
  reqs.length = 0; // 只保留点击后的请求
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
    return el ? (el.textContent || '').replace(/\s+/g, ' ').slice(0, 800) : '';
  });
  console.log('=== PANEL TEXT ===\n' + panel);
  const hasContent = /AI Coding|商业模式|平台型|内容型/.test(panel);
  const hasError = /无法加载文件内容|loadError|load error/i.test(panel);
  console.log('=== RESULT ===');
  console.log('hasContent:', hasContent, ' hasError:', hasError);
  console.log('=== REQUESTS/RESPONSES (after click) ===');
  for (const r of reqs) console.log(JSON.stringify(r));
  await p.screenshot({ path: 'shot_readfile_fixed.png' });
  await b.close();
})();

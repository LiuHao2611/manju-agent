/** 抓所有 >=400 的响应 URL（定位 502 到底打到哪）。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const CID = process.argv[2] || '20835792586250365';
const FILE = 'Coding行业商业模式演变分析.md';
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1500, height: 950 } })).newPage();
  const bad = [];
  const all = [];
  p.on('request', r => { all.push(r.method() + ' ' + r.url()); });
  p.on('requestfailed', r => bad.push('FAILED ' + r.method() + ' ' + r.url() + ' :: ' + (r.failure() || {}).errorText));
  p.on('response', async r => {
    if (r.status() >= 400) {
      let t = ''; try { t = (await r.text()).slice(0, 200); } catch (e) { }
      bad.push(r.status() + ' ' + r.request().method() + ' ' + r.url() + ' :: ' + t);
    }
  });
  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(8000);
  bad.length = 0; all.length = 0;
  await p.evaluate((f) => {
    const el = document.querySelector('.sidebar-next, .detail-panel-container');
    const nodes = [...el.querySelectorAll('*')].filter(n => (n.textContent || '').trim() === f);
    (nodes[nodes.length - 1].closest('button,[role=button],[role=treeitem],li,div') || nodes[nodes.length - 1]).click();
  }, FILE).catch(() => { });
  await p.waitForTimeout(6000);
  console.log('=== NON-2xx / FAILED ===');
  console.log(bad.join('\n') || '(none)');
  console.log('=== 非 8900 源的请求 ===');
  console.log(all.filter(u => !u.includes('127.0.0.1:8900')).slice(0, 20).join('\n') || '(none)');
  await b.close();
})();

import { chromium } from 'playwright';
const b = await chromium.launch({ headless: true });
const ctx = await b.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
const calls = [];
page.on('request', r => {
  const u = r.url();
  if (u.includes('/api/')) calls.push({ m: r.method(), u: u.replace('http://127.0.0.1:8097','').replace('http://127.0.0.1:8099',''), body: r.postData()?.slice(0,200) || '' });
});
await page.goto('http://127.0.0.1:8099/qq-official', { waitUntil: 'domcontentloaded' });
await page.waitForTimeout(1800);
const frame = page.frameLocator('iframe').first();
// 侧栏可能有折叠按钮，先打印所有可见文本
const txt = await frame.locator('body').innerText();
console.log('MENU_TEXT', txt.slice(0,400).replace(/\n/g,' | '));
// 找"节点配置"或"协议端点"文字并点
for (const kw of ['节点配置','协议端点','OneBot']) {
  try {
    const loc = frame.getByText(kw, { exact: false }).first();
    if (await loc.count()) { await loc.click({ timeout: 3000 }); console.log('CLICKED', kw); await page.waitForTimeout(1500); break; }
  } catch(e) { console.log('CLICK_FAIL', kw, e.message.slice(0,80)); }
}
const txt2 = await frame.locator('body').innerText();
console.log('AFTER_TEXT', txt2.slice(0,500).replace(/\n/g,' | '));
console.log('=== API REQUESTS ===');
for (const c of calls) console.log(c.m, c.u, c.body ? ':: '+c.body : '');
await b.close();

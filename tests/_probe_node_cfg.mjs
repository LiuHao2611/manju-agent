import { chromium } from 'playwright';
const b = await chromium.launch({ headless: true });
const ctx = await b.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
const calls = [];
page.on('response', async r => {
  const u = r.url();
  if (u.includes(':8097') || u.includes('/api/')) {
    let body = '';
    try { body = (await r.text()).slice(0, 600); } catch {}
    calls.push({ url: u.replace('http://127.0.0.1:8097',''), status: r.status(), body });
  }
});
const errs = [];
page.on('console', m => { if (m.type()==='error') errs.push(m.text().slice(0,200)); });
page.on('pageerror', e => errs.push('PAGEERROR '+e.message.slice(0,200)));
await page.goto('http://127.0.0.1:8099/qq-official', { waitUntil: 'domcontentloaded' });
await page.waitForTimeout(2000);
// 进 iframe，点左侧"节点配置"
const frame = page.frameLocator('iframe').first();
try {
  console.log('FRAME_URL', await page.locator('iframe').first().getAttribute('src'));
  const bodyTxt = await frame.locator('body').innerText();
  console.log('IFRAME_TEXT_HEAD', bodyTxt.slice(0, 300).replace(/\n/g,' | '));
} catch(e) { console.log('FRAME_ERR', e.message.slice(0,150)); }
console.log('=== API CALLS ===');
for (const c of calls) console.log(c.status, c.url, '::', c.body.replace(/\n/g,' ').slice(0,250));
console.log('=== ERRORS ===', errs.slice(0,5));
await b.close();

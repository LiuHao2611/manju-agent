const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const CID = process.argv[2] || '20835792586250365';
(async () => {
  const b = await chromium.launch({ headless: true });
  const ctx = await b.newContext({ viewport: { width: 1500, height: 950 }, acceptDownloads: true });
  const p = await ctx.newPage();
  const events = [];
  ctx.on('page', pg => events.push('NEW_PAGE ' + pg.url()));
  p.on('download', d => events.push('DOWNLOAD ' + d.suggestedFilename()));
  p.on('framenavigated', f => { if (f === p.mainFrame()) events.push('NAV ' + f.url().slice(0, 90)); });
  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(12000);
  const a = p.locator('a[href*="api/session/artifacts/download"]').first();
  const cnt = await p.locator('a[href*="api/session/artifacts/download"]').count();
  console.log('anchor count =', cnt);
  if (cnt) {
    const attrs = await a.evaluate(el => ({ href: el.getAttribute('href'), target: el.getAttribute('target'), text: (el.textContent||'').trim() }));
    console.log('attrs', JSON.stringify(attrs));
    await a.click({ force: true }).catch(e => events.push('CLICK_ERR ' + e.message.slice(0, 80)));
    await p.waitForTimeout(2500);
  }
  console.log('EVENTS:\n' + events.join('\n'));
  await b.close();
})();

const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

async function checkConv(browser, cid) {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const errs = [];
  page.on('console', m => { if (m.type() === 'error') errs.push(m.text().slice(0, 140)); });
  await page.goto('http://127.0.0.1:8900/conversation/' + cid, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(8000);
  const r = await page.evaluate(() => {
    const hasEmpty = document.body.innerText.includes('暂无对话记录');
    const tl = document.querySelector('.conversation-timeline');
    const items = document.querySelectorAll('.conversation-timeline .message-item, .conversation-timeline [data-message-id], .cr-message, [class*="MessageItem"]');
    const tlText = tl ? tl.innerText.slice(0, 200) : '(no .conversation-timeline)';
    return { hasEmpty, msgItemCount: items.length, tlTextLen: (tl ? tl.innerText : '').length, tlText };
  });
  console.log(`\n### conversation ${cid}`);
  console.log('  hasEmpty(暂无对话记录):', r.hasEmpty);
  console.log('  timeline msg item count:', r.msgItemCount);
  console.log('  timeline text len:', r.tlTextLen);
  console.log('  timeline text head:', JSON.stringify(r.tlText.slice(0, 160)));
  if (errs.length) console.log('  errors:', errs.slice(0, 4));
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  // coding (known content)
  await checkConv(browser, '20835792586250365');
  // a "hi" conv
  await checkConv(browser, '20835792069066060');
  // a sky-blue one with content
  await checkConv(browser, '20835792583587118');
  await browser.close();
})().catch(e => { console.error('ERR', e); process.exit(1); });

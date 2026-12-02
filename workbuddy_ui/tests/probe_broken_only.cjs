const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  await page.goto('http://127.0.0.1:8900/conversation/20835792586250365', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(9000);
  const r = await page.evaluate(() => {
    const hasEmpty = document.body.innerText.includes('暂无对话记录');
    const tl = document.querySelector('.conversation-timeline');
    return {
      hasEmpty,
      tlTextLen: tl ? tl.innerText.length : -1,
      tlHead: tl ? tl.innerText.slice(0, 120) : '(no tl)',
      bodyHasCoding: document.body.innerText.includes('AI Coding') || document.body.innerText.includes('商业模式')
    };
  });
  console.log('AFTER RESTART broken cid:');
  console.log('  hasEmpty(暂无对话记录):', r.hasEmpty);
  console.log('  timeline text len:', r.tlTextLen);
  console.log('  timeline head:', JSON.stringify(r.tlHead));
  console.log('  body mentions topic:', r.bodyHasCoding);
  await browser.close();
})().catch(e => { console.error('ERR', e); process.exit(1); });

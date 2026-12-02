const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

async function openCheck(browser, label) {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  await page.goto('http://127.0.0.1:8900/conversation/20835792586250365', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(9000);
  const r = await page.evaluate(() => {
    const hasEmpty = document.body.innerText.includes('暂无对话记录');
    const tl = document.querySelector('.conversation-timeline');
    return { hasEmpty, tlLen: tl ? tl.innerText.length : -1, head: tl ? tl.innerText.slice(0, 60) : '' };
  });
  console.log(`[${label}] hasEmpty=${r.hasEmpty} tlLen=${r.tlLen} head="${r.head.replace(/\n/g,' ')}"`);
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  // 第一次打开：全新状态
  await openCheck(browser, '1st open');
  // 第二次打开：模拟"再次打开同一会话"，此时内存里 pushed 已残留为 1 —— 修复前这里会复发"暂无对话记录"
  await openCheck(browser, '2nd open (stale pushed=1 scenario)');
  await browser.close();
})().catch(e => { console.error('ERR', e); process.exit(1); });

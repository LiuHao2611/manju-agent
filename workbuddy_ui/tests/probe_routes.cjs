/** 列出侧边栏会话链接与当前路由，便于直接用 URL 打开某条历史会话。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await (await browser.newContext({ viewport: { width: 1400, height: 900 } })).newPage();
  await page.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(7000);
  const info = await page.evaluate(() => ({
    href: location.href,
    anchors: [...document.querySelectorAll('a[href]')].slice(0, 25).map(a => ({ href: a.getAttribute('href'), text: (a.innerText || '').trim().slice(0, 40) })),
    cidAttr: [...document.querySelectorAll('[data-conversation-id], [data-id], [data-session-id]')].slice(0, 10).map(e => ({
      tag: e.tagName, id: e.getAttribute('data-conversation-id') || e.getAttribute('data-id') || e.getAttribute('data-session-id'), text: (e.innerText || '').trim().slice(0, 30) })),
  }));
  console.log(JSON.stringify(info, null, 1));
  await browser.close();
})();

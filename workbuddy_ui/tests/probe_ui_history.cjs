/**
 * 判定 ACP 事件路径是否可用：打开一条**已有历史**的会话，看消息是否渲染。
 * 若能渲染 → 监听绑定正常，问题只在「实时 chunk 的 requestId 绑定」；
 * 若不能 → 整个 ACP 事件消费链路没接上。
 */
const path = require('path');
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await (await browser.newContext({ viewport: { width: 1400, height: 900 } })).newPage();
  await page.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(6000);

  // 侧边栏会话项
  const items = await page.evaluate(() => {
    const out = [];
    document.querySelectorAll('[class*="conversation"], [class*="history"]').forEach(el => {
      const t = (el.innerText || '').trim();
      if (t && t.length > 4 && t.length < 120 && !/查看更多|新建任务/.test(t)) {
        out.push({ cls: (el.className || '').toString().slice(0, 60), text: t.slice(0, 60) });
      }
    });
    return out.slice(0, 12);
  });
  console.log('候选会话项:', JSON.stringify(items, null, 1));

  // 点第二条（最近的真实对话）
  const clicked = await page.evaluate(() => {
    const cands = [...document.querySelectorAll('[class*="conversation-item"], [class*="history-item"], [class*="session-item"]')];
    const el = cands[1] || cands[0];
    if (!el) return null;
    el.click();
    return (el.innerText || '').trim().slice(0, 60);
  });
  console.log('点击:', clicked);
  await page.waitForTimeout(10000);

  const dom = await page.evaluate(() => {
    const txt = document.body.innerText || '';
    const blobs = [...document.querySelectorAll('[class*="markdown"], [class*="content"], [class*="bubble"]')]
      .map(e => (e.innerText || '').trim()).filter(t => t.length > 40);
    return {
      bodyLen: txt.length,
      hasWaiting: txt.includes('等待云端响应'),
      hasThink: txt.includes('深度思考'),
      reasoningNodes: document.querySelectorAll('[class*="reasoning"]').length,
      blobsCount: blobs.length,
      blobSample: blobs.slice(0, 3).map(t => t.slice(0, 120)),
      tail: txt.slice(-400),
    };
  });
  console.log('\n=== 打开历史会话后的 DOM ===');
  console.log(JSON.stringify(dom, null, 1));
  await page.screenshot({ path: path.join(__dirname, 'ui_history.png') });
  await browser.close();
})();

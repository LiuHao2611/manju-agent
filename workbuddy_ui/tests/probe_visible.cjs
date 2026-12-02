/** 验收补丁：打开会话 → 检查 ①消息里是否出现可点击的文件下载链接 ②右侧面板是否自动展开并列出文件。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const CID = process.argv[2] || '20835792586250365';
(async () => {
  const b = await chromium.launch({ headless: true });
  const ctx = await b.newContext({ viewport: { width: 1500, height: 950 } });
  const p = await ctx.newPage();
  const net = [];
  p.on('response', async r => {
    if (/artifacts|filesystem\.Filesystem/.test(r.url())) {
      net.push(r.status() + ' ' + r.url().replace('http://127.0.0.1:8900', ''));
    }
  });
  p.on('console', m => { const t = m.text(); if (/artifact|Artifact|wbArtifact/i.test(t)) net.push('LOG ' + t.slice(0, 160)); });

  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(12000);

  // ① 消息区里的文件链接
  const links = await p.evaluate(() => {
    const list = document.querySelector('.cr-message-list__content') || document.body;
    return [...list.querySelectorAll('a[href*="api/session/artifacts/download"]')].map(a => ({
      text: (a.textContent || '').trim(), href: a.getAttribute('href'),
      target: a.getAttribute('target'), download: a.getAttribute('download'),
      visible: a.getBoundingClientRect().width > 0
    }));
  });

  // ② 右侧面板状态
  const panel = await p.evaluate(() => {
    const el = document.querySelector('.sidebar-next, .detail-panel-container');
    const open = el ? el.getBoundingClientRect().width > 120 : false;
    return { found: !!el, open, width: el ? Math.round(el.getBoundingClientRect().width) : 0,
             text: el ? (el.textContent || '').replace(/\s+/g, ' ').slice(0, 400) : '' };
  });

  console.log('=== MESSAGE LINKS ===');
  console.log(JSON.stringify(links, null, 2));
  console.log('=== PANEL ===');
  console.log(JSON.stringify(panel, null, 2));
  await p.screenshot({ path: 'shot_visible_check.png' });
  console.log('=== NET (artifact/fs) ===');
  console.log(net.slice(-12).join('\n'));
  await b.close();
})();

/** 检查右侧工作空间/产物面板：session/load 之前 listDirectory 失败后是否自愈。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const fs = require('fs');
const CID = process.argv[2] || '20835792583004295';
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  const logs = [];
  p.on('console', m => logs.push(m.type() + ': ' + m.text().slice(0, 200)));
  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(9000);

  const errs = logs.filter(l => /Session config not found|listDirectory failed|file tree/i.test(l));
  console.log('=== 错误 ===\n' + errs.slice(0, 5).join('\n'));

  // 找右侧面板入口（工作空间/文件/产物）
  const btns = await p.evaluate(() => [...document.querySelectorAll('button,[role="button"],[class*="tab"]')]
    .map(n => (n.innerText || n.getAttribute('aria-label') || '').trim())
    .filter(t => t && t.length < 12).slice(0, 60));
  console.log('=== 可点项 ===\n' + JSON.stringify([...new Set(btns)]));

  // 尝试点击含"工作空间/文件/产物/输出"的按钮
  const target = await p.$('text=工作空间');
  if (target) { await target.click().catch(() => { }); await p.waitForTimeout(4000); }
  const panel = await p.evaluate(() => {
    const t = document.body.innerText || '';
    const m = t.match(/(工作空间|文件|产物|输出文件)[\s\S]{0,300}/);
    return { hasErr: /Session config not found|加载失败|无法加载/.test(t), snippet: m ? m[0].slice(0, 300).replace(/\n+/g, ' | ') : '' };
  });
  await p.screenshot({ path: 'shot_ws.png' });
  console.log('=== 面板 ===\n' + JSON.stringify(panel, null, 1));
  await b.close();
})();

/** 分时采样：直开用户会话，观察历史消息何时渲染、文件链接何时出现。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const CID = process.argv[2] || '20835792586250365';
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1450, height: 900 } })).newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  p.on('console', m => { if (m.type() === 'error') errs.push('C ' + m.text().slice(0, 160)); });
  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  for (let i = 1; i <= 9; i++) {
    await p.waitForTimeout(2000);
    const s = await p.evaluate(() => {
      const list = document.querySelector('.cr-message-list__content');
      const txt = (list && list.innerText) || '';
      return {
        frames: document.querySelectorAll('.cr-frame').length,
        len: txt.length,
        note: txt.includes('以下文件已保存'),
        anchors: document.querySelectorAll('a[href*="api/session/artifacts/download"]').length,
        empty: /暂无对话记录/.test(document.body.innerText || '')
      };
    });
    console.log((i * 2) + 's', JSON.stringify(s));
  }
  console.log('ERRORS', JSON.stringify(errs.slice(0, 5)));
  await p.screenshot({ path: 'shot_timed_hist.png' });
  await b.close();
})();

/** 最小验证：直开会话，分时采样"是否有历史消息"，不触发任何面板切换。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const CID = process.argv[2] || '20835792583812173';
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1400, height: 900 } })).newPage();
  const errs = [];
  p.on('console', m => { if (m.type() === 'error') errs.push(m.text().slice(0, 200)); });
  p.on('pageerror', e => errs.push('PAGEERROR ' + String(e).slice(0, 300)));
  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  for (const t of [4000, 7000, 10000]) {
    await p.waitForTimeout(t === 4000 ? 4000 : 3000);
    const s = await p.evaluate(() => {
      const txt = document.body.innerText || '';
      return {
        empty: /暂无对话记录/.test(txt),
        hasNovel: /林晚和陆沉/.test(txt),
        hasAsk: /输出一个800字言情小说/.test(txt),
        frames: document.querySelectorAll('.cr-frame').length,
      };
    });
    console.log(t + 'ms', JSON.stringify(s));
  }
  console.log('ERRORS', JSON.stringify(errs.slice(0, 6)));
  await p.screenshot({ path: 'shot_hist_check.png' });
  await b.close();
})();

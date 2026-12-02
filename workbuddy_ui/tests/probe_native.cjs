/** 原生渲染路径验证：思考卡 + 正文是否各自逐步增长，且只有一张「深度思考」卡。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const fs = require('fs');
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  await p.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(6000);
  const ed = await p.$('[contenteditable="true"]');
  if (!ed) { console.log('NO COMPOSER'); await b.close(); return; }
  await ed.click();
  const text = '用大约250字说明瑞利散射的物理机制，并解释为什么天空是蓝色而日落偏红。' + Date.now().toString(36);
  await p.keyboard.type(text, { delay: 6 });
  await p.waitForTimeout(300);
  const t0 = Date.now();
  await p.keyboard.press('Enter');

  const rows = [];
  let liveShot = false;
  for (let i = 0; i < 130; i++) {
    await p.waitForTimeout(300);
    const s = await p.evaluate(() => {
      const cards = [...document.querySelectorAll('.cr-reasoning')];
      const inner = cards.map(c => (c.querySelector('.cr-collapse__content-inner') || {}).textContent || '');
      const titles = [...document.querySelectorAll('.cr-collapse__title')].map(n => n.textContent.trim());
      const frame = document.querySelector('.cr-frame--left');
      const frameLen = frame ? (frame.textContent || '').length : 0;
      // 正文长度 = 整个 assistant 帧文本 - 思考卡文本（思考卡含标题/耗时等固定文案，故另记 frameLen 供对照）
      const ansLen = frameLen - inner.reduce((a, t) => a + t.length, 0);
      const flowText = frame ? frame.innerText : '';
      return {
        cards: cards.length,
        titleCount: titles.filter(t => t === '深度思考').length,
        titles,
        innerLens: inner.map(t => t.length),
        flowLen: flowText.length,
        ansLen,
        streaming: !!document.querySelector('.cr-collapse--streaming'),
      };
    });
    const dt = ((Date.now() - t0) / 1000).toFixed(1);
    const thoughtLen = Math.max(0, ...s.innerLens);
    rows.push(`${dt}s cards=${s.cards} 深度思考=${s.titleCount} thought=${thoughtLen} ansLen=${s.ansLen} stream=${s.streaming ? 1 : 0} titles=${JSON.stringify(s.titles.slice(0, 5))}`);
    if (!liveShot && thoughtLen > 120) { liveShot = true; await p.screenshot({ path: 'shot_native_thinking.png' }); }
    if (s.ansLen > 400) { await p.screenshot({ path: 'shot_native_answer.png' }); break; }
  }
  fs.writeFileSync('ui_native.txt', rows.join('\n'), 'utf8');
  console.log(rows.join('\n'));
  await b.close();
})();

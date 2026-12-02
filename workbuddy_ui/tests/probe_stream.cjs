/** 300ms 细粒度采样：真实发送路径下思考/正文是否逐步增长，并检查重复卡片。 */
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
  const text = '用大约200字解释为什么天空是蓝色的，必须提到瑞利散射。' + Date.now().toString(36);
  await p.keyboard.type(text, { delay: 6 });
  await p.waitForTimeout(300);
  const t0 = Date.now();
  await p.keyboard.press('Enter');

  const rows = [];
  let shot = false;
  for (let i = 0; i < 120; i++) {
    await p.waitForTimeout(300);
    const s = await p.evaluate(() => {
      const turns = [...document.querySelectorAll('[data-wb-live-turn]')];
      const nat = [...document.querySelectorAll('.cr-reasoning')].filter(n => !n.closest('[data-wb-live-turn]'));
      const inner = document.querySelector('[data-wb-live-turn] .cr-collapse__content-inner');
      const ans = document.querySelector('[data-wb-live-answer]');
      const titles = [...document.querySelectorAll('.cr-collapse__title')].map(n => n.textContent.trim());
      const allInner = [...document.querySelectorAll('.cr-collapse__content-inner')].map(n => (n.textContent || '').length);
      return {
        live: turns.length,
        natReasoning: nat.length,
        allInner: allInner,
        thought: Math.max(0, ...allInner, (inner && inner.textContent || '').length),
        answer: (ans && ans.textContent || '').length,
        collapsed: !!document.querySelector('[data-wb-live-turn] .cr-collapse--collapsed'),
        streaming: !!document.querySelector('.cr-collapse--streaming'),
        waitVisible: /等待云端响应|Waiting for cloud response/.test(document.body.innerText || ''),
        processed: /已处理\s*\d+s/.test(document.body.innerText || ''),
        titles: titles.slice(0, 4),
      };
    });
    const dt = ((Date.now() - t0) / 1000).toFixed(1);
    rows.push(`${dt}s live=${s.live} nat=${s.natReasoning} thought=${s.thought} answer=${s.answer} stream=${s.streaming ? 1 : 0} collapsed=${s.collapsed ? 1 : 0} wait=${s.waitVisible ? 1 : 0} proc=${s.processed ? 1 : 0} inner=${JSON.stringify(s.allInner)} titles=${JSON.stringify(s.titles)}`);
    if (s.answer > 100 && !shot) { shot = true; await p.screenshot({ path: 'shot_stream_live.png' }); }
    if (s.answer > 150 && s.collapsed) break;
  }
  await p.screenshot({ path: 'shot_stream_final.png' });
  fs.writeFileSync('ui_stream.txt', rows.join('\n'), 'utf8');
  console.log(rows.join('\n'));
  await b.close();
})();

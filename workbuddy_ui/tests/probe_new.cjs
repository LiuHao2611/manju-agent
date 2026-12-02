/** 真实路径：新建任务 → 输入 → 发送，观察占位/思考/正文流式。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const path = require('path'); const fs = require('fs');
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  const logs = []; const acp = [];
  p.on('console', m => logs.push(m.type() + ': ' + m.text().slice(0, 300)));
  p.on('request', r => { if (r.url().includes('/_acp/')) acp.push(r.method() + ' ' + r.url().split('/_acp/')[1] + ' ' + (r.postData() || '').slice(0, 60)); });

  await p.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(7000);

  const ed = await p.$('[contenteditable="true"]');
  if (!ed) { console.log('No composer'); await b.close(); return; }
  await ed.click();
  const text = '用大约150字解释为什么天空是蓝色的，并提到瑞利散射。' + Date.now().toString(36);
  await p.keyboard.type(text, { delay: 8 });
  await p.waitForTimeout(300);
  await p.keyboard.press('Enter');
  console.log('已按 Enter 发送');

  for (let i = 0; i < 60; i++) {
    await p.waitForTimeout(1000);
    const s = await p.evaluate(() => ({
      waiting: (document.body.innerText || '').includes('等待云端响应'),
      processing: /已处理\s*\d+s/.test(document.body.innerText || ''),
      live: document.querySelectorAll('[data-wb-live-turn]').length,
      reason: document.querySelectorAll('.cr-reasoning').length,
      thought: (document.querySelector('[data-wb-live-turn] .cr-collapse__content-inner') || {}).textContent || '',
      answer: (document.querySelector('[data-wb-live-answer]') || {}).textContent || '',
      collapsed: !!document.querySelector('[data-wb-live-turn] .cr-collapse--collapsed'),
      bodyTail: (document.body.innerText || '').slice(-120).replace(/\n+/g, ' | '),
    }));
    console.log(`t=${i+1}s live=${s.live} reason=${s.reason} thought=${s.thought.length} answer=${s.answer.length} waiting=${s.waiting} collapsed=${s.collapsed}`);
    if (s.answer.length > 80 && s.collapsed) break;
  }
  console.log('\nACP:', acp.slice(0, 12).join('\n'));
  console.log('\n关键日志:');
  logs.filter(l => /blocked|history-not-ready|createNewSession|Create new session|Session config|session\/prompt/i.test(l)).slice(0, 15).forEach(l => console.log(' ', l));
  fs.writeFileSync(path.join(__dirname, 'ui_new.txt'), logs.join('\n'), 'utf8');
  await b.close();
})();

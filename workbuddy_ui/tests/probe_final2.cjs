/** 端到端验收：发送→完成截图→刷新→历史渲染检查 + 顶部标题检查。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const fs = require('fs');
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  const logs = [];
  p.on('console', m => logs.push(m.type() + ': ' + m.text().slice(0, 220)));
  await p.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(6000);
  const ed = await p.$('[contenteditable="true"]');
  await ed.click();
  const q = '用大约200字解释为什么天空是蓝色，并提到瑞利散射。验收' + Date.now().toString(36);
  await p.keyboard.type(q, { delay: 5 });
  await p.waitForTimeout(300);
  await p.keyboard.press('Enter');
  console.log('sent');

  let done = false;
  for (let i = 0; i < 60; i++) {
    await p.waitForTimeout(500);
    const s = await p.evaluate(() => ({
      cards: document.querySelectorAll('.cr-reasoning').length,
      streaming: !!document.querySelector('.cr-collapse--streaming'),
      processed: /已处理\s*\d+s/.test(document.body.innerText || ''),
      frame: (document.querySelector('.cr-frame--left') || {}).textContent || '',
    }));
    if (!s.streaming && !s.processed && s.frame.length > 200) { done = true; break; }
  }
  console.log('done=', done);
  await p.waitForTimeout(1500);
  await p.screenshot({ path: 'shot_e2e_done.png', fullPage: false });
  const url = p.url();
  const titleLeft = await p.evaluate(() => (document.querySelector('.cr-conversation-title, header h1, [class*="conversation-title"]') || {}).textContent || '');
  const headerText = await p.evaluate(() => {
    const h = document.querySelector('header') || document.querySelector('[class*="top-bar"]');
    return h ? h.innerText.slice(0, 200) : '';
  });

  // 刷新验证历史
  await p.reload({ waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(9000);
  const after = await p.evaluate(() => {
    const flow = document.querySelector('.cr-document__virtual-flow');
    const txt = flow ? flow.innerText : '';
    return {
      url: location.pathname,
      statusLine: (txt.match(/已完成\s*\S+|已处理\s*\S+/) || [''])[0],
      flowLen: txt.length,
      hasUserMsg: txt.includes('瑞利散射'),
      emptyState: /暂无对话|No conversations|开始新对话/.test(document.body.innerText || ''),
      cards: document.querySelectorAll('.cr-reasoning').length,
      titles: [...document.querySelectorAll('.cr-collapse__title')].map(n => n.textContent.trim()).slice(0, 4),
      head: txt.slice(0, 160).replace(/\n+/g, ' | '),
      topTitle: (document.querySelector('[class*="conversation-title"], header h1') || {}).textContent || '',
    };
  });
  await p.screenshot({ path: 'shot_e2e_reload.png' });
  const out = { url, titleLeft, headerText, after, keyLogs: logs.filter(l => /history|Session config|blocked|initialize|session\/load/.test(l)).slice(0, 12) };
  fs.writeFileSync('ui_final2.json', JSON.stringify(out, null, 1), 'utf8');
  console.log(JSON.stringify(out, null, 1).slice(0, 4000));
  await b.close();
})();

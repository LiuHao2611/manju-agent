/** 终端验证：占位存在 + 真实流式 → 思考卡逐字增长、正文逐字增长、等待文案隐藏；并截图。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const path = require('path');
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 }, deviceScaleFactor: 1 })).newPage();
  await p.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(7000);

  const ed = await p.$('[contenteditable="true"]');
  await ed.click();
  const text = '用大约180字解释为什么天空是蓝色的（提到瑞利散射）。' + Date.now().toString(36);
  await p.keyboard.type(text, { delay: 6 });
  await p.keyboard.press('Enter');
  await p.waitForTimeout(2500);

  const before = await p.evaluate(() => ({
    waiting: (document.body.innerText || '').includes('等待云端响应'),
    url: location.href,
    cidCookie: ((document.cookie || '').match(/wb_cid=([^;]+)/) || [])[1] || '',
  }));
  console.log('BEFORE', JSON.stringify(before));

  // 取当前会话 cid（前端刚新建）
  const cid = before.cidCookie || (await p.evaluate(() => (location.pathname.match(/conversation\/(\d+)/) || [])[1] || ''));
  console.log('cid =', cid);
  if (!cid) { console.log('无 cid，退出'); await b.close(); return; }

  const rid = 'fin' + Date.now().toString(36);
  await p.evaluate(async ({ cid, text, rid }) => {
    await fetch('/_acp/' + cid, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ jsonrpc: '2.0', id: 902, method: 'session/prompt',
        params: { sessionId: cid, prompt: [{ type: 'text', text }],
          _meta: { 'codebuddy.ai': { mode: 'craft', model: 'fast-model', conversationId: cid },
                   'codebuddy.ai/conversationRequestId': rid, 'codebuddy.ai/requestId': rid } } })
    });
  }, { cid, text, rid });

  const shots = [];
  for (let i = 0; i < 70; i++) {
    await p.waitForTimeout(1000);
    const s = await p.evaluate(() => ({
      live: document.querySelectorAll('[data-wb-live-turn]').length,
      reason: document.querySelectorAll('.cr-reasoning').length,
      thought: (document.querySelector('[data-wb-live-turn] .cr-collapse__content-inner') || {}).textContent || '',
      answer: (document.querySelector('[data-wb-live-answer]') || {}).textContent || '',
      waitingVisible: Array.from(document.querySelectorAll('*')).some(e => e.children.length === 0 &&
        (e.textContent || '').includes('等待云端响应') && getComputedStyle(e).visibility !== 'hidden'),
      collapsed: !!document.querySelector('[data-wb-live-turn] .cr-collapse--collapsed'),
      title: (document.querySelector('[data-wb-live-turn] .cr-collapse__title') || {}).textContent || '',
    }));
    console.log(`t=${i+1}s live=${s.live} reason=${s.reason} title=${s.title} thought=${s.thought.length} answer=${s.answer.length} waitingVisible=${s.waitingVisible} collapsed=${s.collapsed}`);
    if (!shots.length && s.thought.length > 60 && s.thought.length < 400) { const f = path.join(__dirname, 'shot_stream_early.png'); await p.screenshot({ path: f }); shots.push(f); }
    if (s.answer.length > 60 && s.collapsed) { await p.waitForTimeout(2200); const f = path.join(__dirname, 'shot_done.png'); await p.screenshot({ path: f }); shots.push(f); break; }
  }
  console.log('SHOTS', shots.join(' | '));
  await b.close();
})();

const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
(async () => {
  const b = await chromium.launch({ headless: true });
  const ctx = await b.newContext({ viewport: { width: 1400, height: 900 } });
  const p = await ctx.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push('PAGEERROR: ' + e.message));
  p.on('console', m => { if (m.type() === 'error') errs.push('CONSOLE: ' + m.text().slice(0, 200)); });
  await p.goto('http://127.0.0.1:8900/conversation/20835792454192821', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(6000);
  const base = await p.evaluate(() => ({
    patchFlag: !!window.__wbLiveStream,
    fetchTagged: !!(window.fetch && window.fetch.__wbLiveStream),
    flow: !!document.querySelector('.cr-document__virtual-flow'),
    content: !!document.querySelector('.cr-message-list__content'),
    liveNodes: document.querySelectorAll('[data-wb-live-turn]').length,
    scripts: document.querySelectorAll('script').length,
  }));
  console.log('BASE', JSON.stringify(base));

  const rid = 'pc' + Date.now().toString(36);
  await p.evaluate(async ({ cid, rid }) => {
    await fetch('/_acp/' + cid, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
      jsonrpc: '2.0', id: 901, method: 'session/prompt',
      params: { sessionId: cid, prompt: [{ type: 'text', text: '用一句话解释 HTTP 与 HTTPS 的区别。（' + rid + '）' }],
        _meta: { 'codebuddy.ai': { mode: 'craft', model: 'fast-model', conversationId: cid },
                 'codebuddy.ai/conversationRequestId': rid, 'codebuddy.ai/requestId': rid } } }) });
  }, { cid: '20835792454192821', rid });

  for (let i = 0; i < 20; i++) {
    await p.waitForTimeout(1000);
    const s = await p.evaluate(() => ({
      live: document.querySelectorAll('[data-wb-live-turn]').length,
      reason: document.querySelectorAll('.cr-reasoning').length,
      thought: (document.querySelector('[data-wb-live-turn] .cr-collapse__content-inner') || {}).textContent || '',
      answer: (document.querySelector('[data-wb-live-answer]') || {}).textContent || '',
      flowKids: (document.querySelector('.cr-document__virtual-flow') || {}).childElementCount || 0,
    }));
    console.log(`t=${i+1}s live=${s.live} reason=${s.reason} flowKids=${s.flowKids} thought=${s.thought.length}字 answer=${s.answer.length}字`);
  }
  console.log('\nERRORS:'); errs.slice(0, 12).forEach(e => console.log(' ', e));
  await b.close();
})();

/**
 * 端到端浏览器验收：用「发送」按钮稳定触发，逐秒采样 DOM，验证
 *   ① 深度思考卡是否出现并增长（流式思考）
 *   ② 正文是否逐字增长（流式正文）
 *   ③ 「等待云端响应…」是否消失
 * 同时 hook fetch 记录页面真正收到的 thought/message 文本。
 */
const path = require('path');
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

const URL = 'http://127.0.0.1:8900/';
const PROMPT = '用大约120字说明什么是流式输出。' + Date.now();

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();

  await page.addInitScript(() => {
    window.__txt = { thought: '', message: '', frames: 0 };
    const origFetch = window.fetch.bind(window);
    window.fetch = async function (input, init) {
      const url = typeof input === 'string' ? input : (input && input.url) || '';
      const res = await origFetch(input, init);
      const ct = res.headers.get('content-type') || '';
      if (/\/_acp\//.test(url) && res.body && ct.includes('text/event-stream')) {
        const [a, b] = res.body.tee();
        (async () => {
          const reader = b.getReader();
          const dec = new TextDecoder();
          let buf = '';
          for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            buf += dec.decode(value, { stream: true });
            let i;
            while ((i = buf.indexOf('\n\n')) >= 0) {
              const frame = buf.slice(0, i);
              buf = buf.slice(i + 2);
              const m = frame.match(/data: (\{[\s\S]*\})/);
              if (!m) continue;
              let j; try { j = JSON.parse(m[1]); } catch (e) { continue; }
              const u = (j.params || {}).update || {};
              const t = (u.content || {}).text || '';
              if (u.sessionUpdate === 'agent_thought_chunk') { window.__txt.thought += t; window.__txt.frames++; }
              if (u.sessionUpdate === 'agent_message_chunk') { window.__txt.message += t; window.__txt.frames++; }
            }
          }
        })();
        return new Response(a, { status: res.status, statusText: res.statusText, headers: res.headers });
      }
      return res;
    };
  });

  await page.goto(URL, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(6000);
  const editors = await page.$$('[contenteditable="true"]');
  let target = null;
  for (const el of editors) {
    const box = await el.boundingBox();
    if (box && box.width > 200) { target = el; break; }
  }
  if (!target) { console.log('NO_COMPOSER'); await browser.close(); return; }
  await target.click();
  await page.keyboard.insertText(PROMPT);
  await page.waitForTimeout(500);
  await page.keyboard.press('Enter');

  const t0 = Date.now();
  const timeline = [];
  for (let i = 0; i < 60; i++) {
    await page.waitForTimeout(1000);
    const s = await page.evaluate(() => {
      const got = window.__txt || { thought: '', message: '', frames: 0 };
      const html = document.documentElement.innerHTML;
      const bodyText = document.body.innerText || '';
      const thS = (got.thought || '').slice(0, 14);
      const msS = (got.message || '').slice(0, 14);
      const nodes = document.querySelectorAll('[class*="reasoning"]');
      let thinkLen = 0;
      nodes.forEach(n => { thinkLen += ((n.innerText || '').trim().length); });
      const m = bodyText.match(/已处理\s*(\d+)s/);
      return {
        cards: nodes.length,
        thinkLen,
        waiting: bodyText.includes('等待云端响应'),
        elapsed: m ? Number(m[1]) : null,
        gotThought: (got.thought || '').length,
        gotMessage: (got.message || '').length,
        thinkInDom: !!thS && html.includes(thS),
        msgInDom: !!msS && html.includes(msS),
      };
    });
    timeline.push({ s: Math.round((Date.now() - t0) / 1000), ...s });
  }

  console.log('=== 时间线（变化才打印）===');
  let prev = '';
  for (const r of timeline) {
    const k = `${r.cards}|${r.thinkLen}|${r.waiting}|${r.gotThought}|${r.gotMessage}|${r.thinkInDom}|${r.msgInDom}`;
    if (k === prev) continue;
    prev = k;
    console.log(`t=${String(r.s).padStart(2)}s cards=${r.cards} thinkLen=${r.thinkLen} waiting=${r.waiting} 收到思考=${r.gotThought}字 收到正文=${r.gotMessage}字 thinkInDom=${r.thinkInDom} msgInDom=${r.msgInDom}`);
  }
  const firstCard = timeline.find(r => r.cards > 0);
  const firstMsg = timeline.find(r => r.gotMessage > 0);
  const last = timeline[timeline.length - 1];
  console.log('\n=== 判定 ===');
  console.log('思考卡首次出现:', firstCard ? firstCard.s + 's' : '未出现');
  console.log('正文帧首次到达:', firstMsg ? firstMsg.s + 's' : '未到达');
  console.log('最终: cards=%d thinkLen=%d 收到思考=%d字 收到正文=%d字 waiting=%s',
    last.cards, last.thinkLen, last.gotThought, last.gotMessage, last.waiting);
  console.log('PASS_think_visible =', last.thinkLen > 0 || last.thinkInDom);
  console.log('PASS_answer_streamed =', last.msgInDom || last.gotMessage > 0);

  await page.screenshot({ path: path.join(__dirname, 'ui_send_end.png') });
  await browser.close();
})();

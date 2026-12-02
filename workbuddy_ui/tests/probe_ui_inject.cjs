/**
 * 稳定复现：页面内直接注入 session/prompt（同 cid / 同源 fetch），
 * 逐秒采样 DOM，验证前端是否真的消费 agent_thought_chunk / agent_message_chunk。
 */
const path = require('path');
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

const URL = 'http://127.0.0.1:8900/';
const PROMPT = '用大约120字说明什么是流式输出。' + Date.now();

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  const page = await ctx.newPage();

  await page.addInitScript(() => {
    window.__txt = { thought: '', message: '', cid: '' };
    const origFetch = window.fetch.bind(window);
    window.fetch = async function (input, init) {
      const url = typeof input === 'string' ? input : (input && input.url) || '';
      const m = url.match(/\/_acp\/([A-Za-z0-9_-]+)/);
      if (m) window.__txt.cid = m[1];
      const res = await origFetch(input, init);
      const ct = res.headers.get('content-type') || '';
      if (/\/_acp\//.test(url) && res.body && ct.includes('text/event-stream')) {
        const [a, b] = res.body.tee();
        (async () => {
          const reader = b.getReader(); const dec = new TextDecoder(); let buf = '';
          for (;;) {
            const { done, value } = await reader.read(); if (done) break;
            buf += dec.decode(value, { stream: true });
            let i;
            while ((i = buf.indexOf('\n\n')) >= 0) {
              const frame = buf.slice(0, i); buf = buf.slice(i + 2);
              const mm = frame.match(/data: (\{[\s\S]*\})/); if (!mm) continue;
              let j; try { j = JSON.parse(mm[1]); } catch (e) { continue; }
              const u = (j.params || {}).update || {}; const t = (u.content || {}).text || '';
              if (u.sessionUpdate === 'agent_thought_chunk') window.__txt.thought += t;
              if (u.sessionUpdate === 'agent_message_chunk') window.__txt.message += t;
            }
          }
        })();
        return new Response(a, { status: res.status, statusText: res.statusText, headers: res.headers });
      }
      return res;
    };
  });

  await page.goto(URL, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(7000);
  // 先打开一条已有历史会话，确保进入会话视图（同源 SSE 建立）
  const target = process.argv[2] || '20835792454192821';
  const opened = await page.evaluate((t) => {
    const el = document.querySelector(`[data-conversation-id="${t}"]`);
    if (!el) return false;
    el.scrollIntoView(); el.click();
    const btn = el.querySelector('button, [role="button"]');
    if (btn) btn.click();
    return true;
  }, target);
  console.log('打开会话', target, '->', opened);
  await page.waitForTimeout(9000);
  const pre = await page.evaluate(() => ({
    bodyLen: (document.body.innerText || '').length,
    tail: (document.body.innerText || '').slice(-260),
  }));
  console.log('打开后 DOM:', JSON.stringify(pre));
  const cid = await page.evaluate(() => (window.__txt || {}).cid);
  console.log('页面当前会话 cid =', cid);
  if (!cid) { console.log('NO_CID'); await browser.close(); return; }

  const reqId = '01a1' + Date.now().toString(16) + 'e2e';
  const body = {
    jsonrpc: '2.0', id: 99, method: 'session/prompt',
    params: {
      sessionId: cid,
      prompt: [{ type: 'text', text: PROMPT }],
      _meta: {
        'codebuddy.ai': { mode: 'craft', model: 'fast-model', conversationId: cid },
        'codebuddy.ai/conversationRequestId': reqId,
        'codebuddy.ai/requestId': reqId,
      },
    },
  };
  await page.evaluate(async ({ cid, body }) => {
    const r = await fetch('/_acp/' + cid, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    window.__postResp = (await r.text()).slice(0, 300);
  }, { cid, body });
  console.log('POST 响应:', await page.evaluate(() => window.__postResp));

  const t0 = Date.now();
  const timeline = [];
  for (let i = 0; i < 55; i++) {
    await page.waitForTimeout(1000);
    const s = await page.evaluate(() => {
      const got = window.__txt || {};
      const html = document.documentElement.innerHTML;
      const bodyText = document.body.innerText || '';
      const thS = (got.thought || '').slice(0, 14);
      const msS = (got.message || '').slice(0, 14);
      const nodes = document.querySelectorAll('[class*="reasoning"]');
      let thinkLen = 0; nodes.forEach(n => { thinkLen += ((n.innerText || '').trim().length); });
      return {
        cards: nodes.length, thinkLen,
        waiting: bodyText.includes('等待云端响应'),
        gotThought: (got.thought || '').length, gotMessage: (got.message || '').length,
        thinkInDom: !!thS && html.includes(thS),
        msgInDom: !!msS && html.includes(msS),
        hasTitle: bodyText.includes('深度思考'),
      };
    });
    timeline.push({ s: Math.round((Date.now() - t0) / 1000), ...s });
  }

  console.log('\n=== 时间线（变化才打印）===');
  let prev = '';
  for (const r of timeline) {
    const k = `${r.cards}|${r.thinkLen}|${r.waiting}|${r.gotThought}|${r.gotMessage}|${r.thinkInDom}|${r.msgInDom}|${r.hasTitle}`;
    if (k === prev) continue;
    prev = k;
    console.log(`t=${String(r.s).padStart(2)}s cards=${r.cards} thinkLen=${r.thinkLen} title=${r.hasTitle} waiting=${r.waiting} 收到思考=${r.gotThought} 收到正文=${r.gotMessage} thinkInDom=${r.thinkInDom} msgInDom=${r.msgInDom}`);
  }
  const last = timeline[timeline.length - 1];
  console.log('\n=== 判定 ===');
  console.log('PASS_frames_received =', last.gotThought + last.gotMessage > 0);
  console.log('PASS_think_visible  =', last.thinkInDom || last.cards > 0);
  console.log('PASS_answer_visible =', last.msgInDom);
  await page.screenshot({ path: path.join(__dirname, 'ui_inject.png') });
  await browser.close();
})();

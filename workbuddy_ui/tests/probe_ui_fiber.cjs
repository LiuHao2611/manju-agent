/**
 * 读 React fiber：定位 request store 内部的 assistantMessage / content，
 * 判定「内容进了 store 却没渲染」还是「内容根本没进 store」。
 */
const path = require('path');
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

const URL = 'http://127.0.0.1:8900/';
const PROMPT = '用大约100字说明什么是流式输出。' + Date.now();

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  const page = await ctx.newPage();

  await page.addInitScript(() => {
    window.__txt = { thought: '', message: '' };
    const origFetch = window.fetch.bind(window);
    window.fetch = async function (input, init) {
      const url = typeof input === 'string' ? input : (input && input.url) || '';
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
              const m = frame.match(/data: (\{[\s\S]*\})/); if (!m) continue;
              let j; try { j = JSON.parse(m[1]); } catch (e) { continue; }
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
    // fiber 遍历工具
    window.__fiberScan = function () {
      const rootEl = document.getElementById('root') || document.body;
      const reactKeys = Object.keys(rootEl).filter(k => k.startsWith('__reactContainer$') || k.startsWith('__reactFiber$'));
      let fiber = null;
      for (const k of reactKeys) { const v = rootEl[k]; if (v && v.tag !== undefined) { fiber = v; break; } }
      if (!fiber) return { err: 'no-fiber', reactKeys };
      const hits = [];
      const seen = new Set();
      let count = 0;
      const walk = (f, depth) => {
        if (!f || depth > 300 || count > 40000) return;
        count++;
        [f.memoizedProps, f.memoizedState].forEach((o, oi) => {
          if (!o || typeof o !== 'object') return;
          try {
            const keys = Object.keys(o);
            const hasReq = keys.includes('requests') || keys.includes('assistantMessage') || keys.includes('currentRequestId');
            if (hasReq && !seen.has(o)) {
              seen.add(o);
              const reqs = o.requests || (o.activeCollection ? null : null);
              const summary = { from: oi === 0 ? 'props' : 'state', keys: keys.slice(0, 14) };
              if (Array.isArray(o.requests)) {
                summary.requestCount = o.requests.length;
                summary.items = o.requests.slice(-3).map(r => ({
                  id: String(r.id).slice(0, 18),
                  state: r.state,
                  amParts: r.assistantMessage && Array.isArray(r.assistantMessage.content)
                    ? r.assistantMessage.content.map(c => ({ type: c.type, len: (c.text || '').length }))
                    : null,
                  userLen: (r.userMessage && Array.isArray(r.userMessage.content))
                    ? r.userMessage.content.map(c => (c.text || '').length).reduce((a, b) => a + b, 0) : null,
                }));
              }
              if (typeof o.currentRequestId === 'string') summary.currentRequestId = o.currentRequestId.slice(0, 20);
              hits.push(summary);
            }
          } catch (e) { /* ignore */ }
        });
        walk(f.child, depth + 1);
        walk(f.sibling, depth + 1);
      };
      walk(fiber, 0);
      return { fibers: count, hits: hits.slice(0, 8) };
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
  const btn = await page.$('button[aria-label="发送"]');
  if (btn) await btn.click(); else await page.keyboard.press('Enter');

  await page.waitForTimeout(25000);

  const out = await page.evaluate(() => {
    const got = window.__txt || {};
    const scan = window.__fiberScan ? window.__fiberScan() : { err: 'no-scan' };
    const bodyText = document.body.innerText || '';
    return {
      received: { thought: (got.thought || '').length, message: (got.message || '').length },
      waiting: bodyText.includes('等待云端响应'),
      thinkingInDom: bodyText.includes('深度思考'),
      scan,
    };
  });
  console.log(JSON.stringify(out, null, 1));
  await page.screenshot({ path: path.join(__dirname, 'ui_fiber.png') });
  await browser.close();
})();

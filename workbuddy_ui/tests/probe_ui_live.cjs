/**
 * 实时对话探针：抓 pageerror / console / 逐秒 DOM，判断"收到帧但 DOM 不渲染"的确切断点。
 * 用法：node tests/probe_ui_live.cjs [cid] [等待秒数]
 */
const path = require('path');
const fs = require('fs');
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

const CID = process.argv[2] || '20835792454192821';
const WAIT = parseInt(process.argv[3] || '70', 10);

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  const page = await ctx.newPage();

  const logs = [];
  const errors = [];
  const t0 = Date.now();
  const stamp = () => ((Date.now() - t0) / 1000).toFixed(1) + 's';

  page.on('console', m => {
    const txt = m.text();
    logs.push(`[${stamp()}] ${m.type()}: ${txt}`.slice(0, 500));
  });
  page.on('pageerror', e => {
    errors.push(`[${stamp()}] PAGEERROR: ${e && e.message}\n${(e && e.stack || '').split('\n').slice(0, 6).join('\n')}`);
  });

  // 统计 SSE 帧（tee body）
  const frames = { thoughtChars: 0, msgChars: 0, thoughtFrames: 0, msgFrames: 0, endTurn: 0 };
  await page.addInitScript(() => {
    window.__SSE_STATS__ = { thoughtChars: 0, msgChars: 0, thoughtFrames: 0, msgFrames: 0, endTurn: 0 };
    const origFetch = window.fetch;
    window.fetch = async function (...args) {
      const res = await origFetch.apply(this, args);
      try {
        const url = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url) || '';
        const ct = res.headers.get('content-type') || '';
        if (url.includes('/_acp/') && ct.includes('event-stream') && res.body) {
          const [a, b] = res.body.tee();
          (async () => {
            const rd = b.getReader();
            const dec = new TextDecoder();
            let buf = '';
            for (;;) {
              const { done, value } = await rd.read();
              if (done) break;
              buf += dec.decode(value, { stream: true });
              const parts = buf.split('\n\n');
              buf = parts.pop();
              for (const p of parts) {
                const m = p.match(/^data: (.*)$/m);
                if (!m) continue;
                let o; try { o = JSON.parse(m[1]); } catch { continue; }
                const su = o.params && o.params.update && o.params.update.sessionUpdate;
                if (o.method === 'session/endTurn') window.__SSE_STATS__.endTurn++;
                if (su === 'agent_thought_chunk') {
                  window.__SSE_STATS__.thoughtFrames++;
                  window.__SSE_STATS__.thoughtChars += (o.params.update.content.text || '').length;
                }
                if (su === 'agent_message_chunk') {
                  window.__SSE_STATS__.msgFrames++;
                  window.__SSE_STATS__.msgChars += (o.params.update.content.text || '').length;
                }
              }
            }
          })().catch(() => {});
          return new Response(a, { status: res.status, statusText: res.statusText, headers: res.headers });
        }
      } catch (e) { /* ignore */ }
      return res;
    };
  });

  // ★ 直接按官方路由 /conversation/:id 打开会话（click 侧栏项在 headless 下不触发导航）
  await page.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(7000);
  const state0 = await page.evaluate(() => ({
    url: location.href,
    waiting: (document.body.innerText || '').includes('等待云端响应'),
    tail: (document.body.innerText || '').slice(-240).replace(/\n+/g, ' | '),
  }));
  console.log('打开后状态:', JSON.stringify(state0));

  // 注入 prompt（绕开 history-not-ready 拦截）
  const rid = 'probe' + Date.now().toString(36);
  const inject = await page.evaluate(async ({ cid, rid }) => {
    const body = {
      jsonrpc: '2.0', id: 900,
      method: 'session/prompt',
      params: {
        sessionId: cid,
        prompt: [{ type: 'text', text: '请用大约200字解释什么是 TCP 三次握手，并说明为什么需要三次而不是两次。（' + rid + '）' }],
        _meta: {
          'codebuddy.ai': { mode: 'craft', model: 'fast-model', conversationId: cid },
          'codebuddy.ai/conversationRequestId': rid,
          'codebuddy.ai/requestId': rid,
        },
      },
    };
    const r = await fetch('/_acp/' + cid, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    return { status: r.status, text: (await r.text()).slice(0, 200) };
  }, { cid: CID, rid });
  console.log('注入 session/prompt:', JSON.stringify(inject));

  // 逐秒采样 DOM
  const samples = [];
  for (let i = 0; i < WAIT; i++) {
    await page.waitForTimeout(1000);
    const s = await page.evaluate(() => {
      const st = window.__SSE_STATS__ || {};
      const body = document.body.innerText || '';
      const reasonCount = document.querySelectorAll('.cr-reasoning').length;
      const hasTitle = body.includes('深度思考');
      const hasWaiting = body.includes('等待云端响应');
      // 找 assistant 气泡附近的文本
      const nodes = Array.from(document.querySelectorAll('[class*="reasoning"], [class*="thinking"], [class*="thought"]'));
      return {
        thoughtChars: st.thoughtChars, msgChars: st.msgChars,
        tf: st.thoughtFrames, mf: st.msgFrames, endTurn: st.endTurn,
        crReasoning: reasonCount,
        title: hasTitle,
        waiting: hasWaiting,
        tail: body.slice(-160).replace(/\n+/g, ' | '),
        nodeCls: nodes.slice(0, 4).map(n => n.className).join(' ; ').slice(0, 200),
      };
    });
    samples.push(s);
    console.log(`t=${i + 1}s 帧(thought=${s.tf}/${s.thoughtChars}字 msg=${s.mf}/${s.msgChars}字 endTurn=${s.endTurn}) .cr-reasoning=${s.crReasoning} 标题=${s.title} 等待=${s.waiting}`);
    if (s.tf > 0 && i > 3) {
      console.log('    nodeCls:', s.nodeCls);
    }
  }

  const out = {
    inject,
    errors,
    finalStats: await page.evaluate(() => window.__SSE_STATS__),
    samples,
    logs,
  };
  fs.writeFileSync(path.join(__dirname, 'ui_live.txt'),
    JSON.stringify(out, null, 1), 'utf8');

  console.log('\n=== pageerror ===');
  errors.forEach(e => console.log(e));
  console.log('\n=== 含 Invalid/error/schema/Zod 的 console ===');
  logs.filter(l => /invalid|error|zod|schema|fail|stale|generation/i.test(l)).slice(-40).forEach(l => console.log(l));

  await browser.close();
})();

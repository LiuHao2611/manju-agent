/**
 * 浏览器端终极探针：逐帧解析 SSE，记录每条 sessionUpdate 的类型/文本长度/messageId，
 * 与 DOM 渲染结果对照，精确定位「收到却没渲染」的环节。
 */
const path = require('path');
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

const URL = 'http://127.0.0.1:8900/';
const PROMPT = '用一句话说明什么是流式输出。' + Date.now();

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  const logs = [];
  page.on('console', m => logs.push({ type: m.type(), text: m.text() }));

  await page.addInitScript(() => {
    window.__frames = [];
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
          try {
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
                let j = null;
                try { j = JSON.parse(m[1]); } catch (e) { continue; }
                const u = (j.params && j.params.update) || {};
                window.__frames.push({
                  t: Date.now(),
                  method: j.method || '',
                  su: u.sessionUpdate || '',
                  len: ((u.content || {}).text || '').length,
                  mid: u.messageId || '',
                  rid: ((u._meta || {})['codebuddy.ai'] || {}).requestId || '',
                  sid: (j.params || {}).sessionId || '',
                });
              }
            }
          } catch (e) {
            window.__frames.push({ t: Date.now(), method: 'READER_ERR', su: String(e).slice(0, 120) });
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
  await page.waitForTimeout(300);
  await page.keyboard.press('Enter');

  await page.waitForTimeout(40000);

  const frames = await page.evaluate(() => window.__frames || []);
  const dom = await page.evaluate(() => {
    const txt = document.body.innerText || '';
    return {
      waiting: txt.includes('等待云端响应'),
      hasTitle: txt.includes('深度思考'),
      reasoningNodes: document.querySelectorAll('[class*="reasoning"]').length,
      collapseNodes: document.querySelectorAll('[class*="collapse"]').length,
      tail: txt.slice(-260),
    };
  });

  const byType = {};
  frames.forEach(f => { byType[f.method + '|' + f.su] = (byType[f.method + '|' + f.su] || 0) + 1; });
  console.log('=== 收到帧类型统计（总 %d 帧）===', frames.length);
  Object.entries(byType).sort((a, b) => b[1] - a[1]).forEach(([k, v]) => console.log('  ', k, v));

  const chunkFrames = frames.filter(f => f.su === 'agent_thought_chunk' || f.su === 'agent_message_chunk');
  console.log('\n=== chunk 帧样例（前 5 / 后 3）===');
  chunkFrames.slice(0, 5).forEach(f => console.log('  ', f.su, 'len=', f.len, 'mid=', f.mid, 'rid=', f.rid, 'sid=', f.sid));
  chunkFrames.slice(-3).forEach(f => console.log('  ', f.su, 'len=', f.len, 'mid=', f.mid));
  console.log('chunk 帧总数:', chunkFrames.length,
    '| thought:', chunkFrames.filter(f => f.su === 'agent_thought_chunk').length,
    '| message:', chunkFrames.filter(f => f.su === 'agent_message_chunk').length);
  if (chunkFrames.length > 1) {
    const t0 = chunkFrames[0].t, t1 = chunkFrames[chunkFrames.length - 1].t;
    console.log('chunk 首末跨度:', ((t1 - t0) / 1000).toFixed(1) + 's');
  }

  console.log('\n=== DOM ===');
  console.log(JSON.stringify(dom, null, 1));

  const errs = logs.filter(l => l.type === 'error' || l.type === 'warn');
  console.log('\n=== error/warn 控制台（去重前 15 条）===');
  const seen = new Set();
  errs.forEach(l => {
    const t = (l.text || '').replace(/\s+/g, ' ').slice(0, 220);
    if (!t || seen.has(t)) return;
    seen.add(t);
    console.log(' -', l.type, t);
  });
  console.log('error/warn 总条数:', errs.length);

  await page.screenshot({ path: path.join(__dirname, 'ui_v3_end.png') });
  await browser.close();
})();

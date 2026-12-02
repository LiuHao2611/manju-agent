/**
 * 浏览器端深挖：hook window.fetch 记录 SSE 帧是否真的到达页面，
 * 并全量抓控制台（含 info/log/warn），定位前端为何不应用 chunk。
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
  page.on('pageerror', e => logs.push({ type: 'pageerror', text: String(e) }));

  await page.addInitScript(() => {
    window.__sse = [];
    const origFetch = window.fetch.bind(window);
    window.fetch = async function (input, init) {
      const url = typeof input === 'string' ? input : (input && input.url) || '';
      const res = await origFetch(input, init);
      if (/\/_acp\//.test(url)) {
        const ct = (res.headers.get('content-type') || '');
        window.__sse.push({ t: Date.now(), phase: 'headers', url, status: res.status, ct });
        if (res.body && ct.includes('text/event-stream')) {
          const [a, b] = res.body.tee();
          (async () => {
            const reader = b.getReader();
            const dec = new TextDecoder();
            let buf = '';
            let frames = 0;
            try {
              for (;;) {
                const { done, value } = await reader.read();
                if (done) { window.__sse.push({ t: Date.now(), phase: 'eof', frames }); break; }
                buf += dec.decode(value, { stream: true });
                let i;
                while ((i = buf.indexOf('\n\n')) >= 0) {
                  const frame = buf.slice(0, i);
                  buf = buf.slice(i + 2);
                  frames++;
                  if (frames <= 3 || frames % 40 === 0) {
                    window.__sse.push({ t: Date.now(), phase: 'frame', n: frames, preview: frame.replace(/\s+/g, ' ').slice(0, 220) });
                  }
                }
              }
            } catch (e) {
              window.__sse.push({ t: Date.now(), phase: 'reader_err', err: String(e) });
            }
          })();
          return new Response(a, { status: res.status, statusText: res.statusText, headers: res.headers });
        }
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

  await page.waitForTimeout(35000);

  const dom = await page.evaluate(() => {
    const txt = document.body.innerText || '';
    return {
      textLen: txt.length,
      waiting: txt.includes('等待云端响应'),
      hasTitle: txt.includes('深度思考'),
      reasoningNodes: document.querySelectorAll('[class*="reasoning"]').length,
      tail: txt.slice(-600),
    };
  });
  const sse = await page.evaluate(() => window.__sse || []);

  console.log('=== SSE 帧到达情况 ===');
  console.log('记录条数:', sse.length);
  sse.slice(0, 6).forEach(r => console.log(' ', r.phase, r.status || '', r.ct || '', r.n || '', (r.preview || r.err || '').slice(0, 200)));
  const eofs = sse.filter(r => r.phase === 'eof');
  console.log('EOF 次数:', eofs.length, '各连接帧数:', eofs.map(e => e.frames).join(','));
  const maxFrame = sse.filter(r => r.phase === 'frame').reduce((m, r) => Math.max(m, r.n || 0), 0);
  console.log('最大帧序号:', maxFrame);

  console.log('\n=== DOM ===');
  console.log(JSON.stringify(dom, null, 1));

  console.log('\n=== 控制台（全量，截断）===');
  logs.forEach(l => {
    const t = (l.text || '').replace(/\s+/g, ' ');
    if (!t) return;
    console.log(' -', l.type, t.slice(0, 240));
  });
  console.log('控制台条数:', logs.length);

  await page.screenshot({ path: path.join(__dirname, 'ui_v2_end.png'), fullPage: false });
  await browser.close();
})();

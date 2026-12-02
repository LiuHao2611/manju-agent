/**
 * 判定决定性差异：前端究竟「没渲染」还是「渲染了但被占位遮住」。
 * 做法：抓到 chunk 原文后，在页面里检查该文本是否存在于 DOM（innerHTML/innerText），
 *      并 dump 助手消息容器的 outerHTML 结构。
 */
const path = require('path');
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

const URL = 'http://127.0.0.1:8900/';
const PROMPT = '用一句话说明什么是流式输出。' + Date.now();

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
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

  await page.waitForTimeout(30000);

  const info = await page.evaluate(() => {
    const got = window.__txt || { thought: '', message: '' };
    const thSnippet = (got.thought || '').slice(0, 18);
    const msSnippet = (got.message || '').slice(0, 18);
    const html = document.documentElement.innerHTML;
    const bodyText = document.body.innerText || '';
    // 找助手容器：包含"已处理"的最小元素
    let node = null;
    const all = document.querySelectorAll('div,section,article');
    for (const el of all) {
      const t = el.innerText || '';
      if (t.includes('已处理') && t.length < 400) { node = el; break; }
    }
    let outer = '';
    let p = node;
    for (let i = 0; i < 4 && p; i++) { p = p.parentElement; }
    if (p) outer = p.outerHTML.slice(0, 2600);
    return {
      gotThoughtLen: (got.thought || '').length,
      gotMessageLen: (got.message || '').length,
      thoughtSnippet: thSnippet,
      messageSnippet: msSnippet,
      thoughtInHtml: !!thSnippet && html.includes(thSnippet),
      messageInHtml: !!msSnippet && html.includes(msSnippet),
      thoughtInInnerText: !!thSnippet && bodyText.includes(thSnippet),
      messageInInnerText: !!msSnippet && bodyText.includes(msSnippet),
      nodeOuter: outer,
    };
  });

  console.log('=== 收到文本 vs DOM ===');
  console.log('thought 收到字数:', info.gotThoughtLen, '| 片段:', info.thoughtSnippet);
  console.log('message 收到字数:', info.gotMessageLen, '| 片段:', info.messageSnippet);
  console.log('thought 在 innerHTML 中:', info.thoughtInHtml, '| 在 innerText 中:', info.thoughtInInnerText);
  console.log('message 在 innerHTML 中:', info.messageInHtml, '| 在 innerText 中:', info.messageInInnerText);
  console.log('\n=== 助手容器 outerHTML（截断 2600）===');
  console.log(info.nodeOuter);

  await page.screenshot({ path: path.join(__dirname, 'ui_v4_end.png') });
  await browser.close();
})();

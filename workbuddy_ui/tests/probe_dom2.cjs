const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  await page.goto('http://127.0.0.1:8900/conversation/20835792586250365', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(8000);
  const info = await page.evaluate(() => {
    function walk(el, depth, out, maxDepth) {
      if (depth > maxDepth) return;
      const cls = (el.className && typeof el.className === 'string') ? el.className.trim() : '';
      const tag = el.tagName.toLowerCase();
      const directText = Array.from(el.childNodes)
        .filter(n => n.nodeType === 3)
        .map(n => n.textContent.trim()).filter(Boolean).join(' ').slice(0, 50);
      out.push('  '.repeat(depth) + '<' + tag + ' class="' + cls.slice(0, 55) + '">' + (directText ? ' "' + directText + '"' : ''));
      for (const c of el.children) walk(c, depth + 1, out, maxDepth);
    }
    const pres = Array.from(document.querySelectorAll('pre, .markdown, [class*="markdown"], [class*="code"], [class*="artifact"], [class*="file"], [class*="tool"]'));
    const seen = new Set();
    const summaries = [];
    for (const p of pres) {
      const cls = (p.className && typeof p.className === 'string') ? p.className : '';
      const txt = (p.innerText || '').length;
      const head = (p.innerText || '').slice(0, 50).replace(/\n/g, ' ');
      const key = cls + '|' + txt;
      if (seen.has(key)) continue;
      seen.add(key);
      summaries.push({ tag: p.tagName, cls: cls.slice(0, 70), textLen: txt, head });
    }
    const out = [];
    const tl = document.querySelector('.conversation-timeline') || document.body;
    walk(tl, 0, out, 4);
    return { blockSummaries: summaries.slice(0, 20), shallowTree: out.slice(0, 70) };
  });
  console.log('=== candidate code/artifact/tool blocks ===');
  for (const b of info.blockSummaries) console.log(JSON.stringify(b));
  console.log('=== shallow DOM tree of timeline (depth<=4) ===');
  console.log(info.shallowTree.join('\n'));
  await browser.close();
})().catch(e => { console.error('ERR', e); process.exit(1); });

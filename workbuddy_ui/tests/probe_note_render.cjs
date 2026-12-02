const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const CID = process.argv[2] || '20835792586250365';
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1500, height: 950 } })).newPage();
  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(12000);
  const out = await p.evaluate(() => {
    const list = document.querySelector('.cr-message-list__content') || document.body;
    const txt = list.innerText || '';
    const idx = txt.indexOf('以下文件已保存');
    const idx2 = txt.indexOf('已为你写入文件');
    // 找包含「以下文件已保存」的元素，向上取 3 层 dump
    let holder = null;
    const walk = document.createTreeWalker(list, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = walk.nextNode())) {
      if ((n.textContent || '').includes('以下文件已保存')) { holder = n.parentElement; break; }
      if ((n.textContent || '').includes('已为你写入文件')) { holder = n.parentElement; break; }
    }
    let chain = [];
    let e = holder;
    for (let i = 0; i < 4 && e; i++) { chain.push(e.tagName + '.' + (e.className || '')); e = e.parentElement; }
    return {
      hasNewNote: idx >= 0, hasOldNote: idx2 >= 0,
      tailText: txt.slice(Math.max(0, txt.length - 300)),
      chain,
      holderHTML: holder ? holder.outerHTML.slice(0, 1200) : '',
      anchorCount: list.querySelectorAll('a').length,
      anchors: [...list.querySelectorAll('a')].slice(-5).map(a => ({ t: (a.textContent||'').slice(0,40), h: a.getAttribute('href') }))
    };
  });
  console.log(JSON.stringify(out, null, 2));
  await b.close();
})();

const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  await p.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(7000);
  const ed = await p.$('[contenteditable="true"]');
  await ed.click(); await p.keyboard.type('测试' + Date.now(), { delay: 5 }); await p.keyboard.press('Enter');
  await p.waitForTimeout(3000);
  const info = await p.evaluate(() => {
    const out = [];
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = walk.nextNode())) {
      const t = (n.nodeValue || '').trim();
      if (t.indexOf('等待云端响应') >= 0) {
        const el = n.parentElement;
        out.push({ text: t.slice(0, 30), tag: el.tagName, cls: (el.className || '').toString().slice(0, 60),
                   inFlow: !!el.closest('.cr-document__virtual-flow'), display: getComputedStyle(el).display,
                   vis: getComputedStyle(el).visibility, op: getComputedStyle(el).opacity,
                   parentCls: (el.parentElement && el.parentElement.className || '').toString().slice(0, 60) });
      }
    }
    return out;
  });
  console.log(JSON.stringify(info, null, 1));
  await b.close();
})();

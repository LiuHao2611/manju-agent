/** dump 一轮完成后的虚拟列表结构，定位"正文"节点选择器。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  await p.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(6000);
  const ed = await p.$('[contenteditable="true"]');
  await ed.click();
  await p.keyboard.type('用大约120字说明瑞利散射。' + Date.now().toString(36), { delay: 6 });
  await p.waitForTimeout(300);
  await p.keyboard.press('Enter');
  await p.waitForTimeout(14000);
  const info = await p.evaluate(() => {
    const flow = document.querySelector('.cr-document__virtual-flow');
    if (!flow) return { err: 'no flow' };
    const walk = (el, depth) => {
      const out = [];
      for (const c of el.children) {
        const cls = c.className && typeof c.className === 'string' ? c.className : '';
        out.push('  '.repeat(depth) + '<' + c.tagName.toLowerCase() + '> .' + cls.split(' ').join('.') + ' len=' + (c.textContent || '').length);
        if (depth < 3) out.push(...walk(c, depth + 1));
      }
      return out;
    };
    return { tree: walk(flow, 0) };
  });
  console.log(info.tree ? info.tree.join('\n') : JSON.stringify(info));
  await b.close();
})();

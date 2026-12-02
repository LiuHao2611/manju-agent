/** 刷新后点击「已完成 Ns」折叠头，验证思考内容是否可展开（而非空白）。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const CID = process.argv[2] || '20835792583004295';
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(9000);
  const before = await p.evaluate(() => ({
    collapses: [...document.querySelectorAll('[class*="collapse"]')].map(n => (n.className + ' | ' + (n.innerText || '').slice(0, 40))).slice(0, 8),
    reasonings: document.querySelectorAll('.cr-reasoning').length,
  }));
  console.log('before', JSON.stringify(before, null, 1));

  const hdr = await p.$('text=已完成');
  if (hdr) {
    await hdr.click().catch(e => console.log('click err', String(e).slice(0, 80)));
    await p.waitForTimeout(1200);
  } else console.log('no 已完成 element');
  const inner2 = await p.$('.cr-reasoning .cr-collapse__header');
  if (inner2) { await inner2.click().catch(() => { }); await p.waitForTimeout(1000); }
  const after = await p.evaluate(() => ({
    reasonings: document.querySelectorAll('.cr-reasoning').length,
    inner: [...document.querySelectorAll('.cr-collapse__content-inner')].map(n => (n.textContent || '').length),
    bodyHasThought: /瑞利散射|粒子尺寸|用户需求/.test(document.body.innerText || ''),
    tail: (document.querySelector('.cr-document__virtual-flow') || {}).innerText?.slice(0, 120),
  }));
  console.log('after', JSON.stringify(after, null, 1));
  await p.screenshot({ path: 'shot_fold_open.png' });
  await b.close();
})();

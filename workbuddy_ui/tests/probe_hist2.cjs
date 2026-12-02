/** 验证：① 直开已有会话历史是否渲染 ② 刷新后是否渲染 ③ 在已有会话里续发是否重复渲染 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const fs = require('fs');
const CID = process.argv[2] || '20835792582705913';
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 920 } })).newPage();
  const snap = async (tag) => {
    const s = await p.evaluate(() => {
      const flow = document.querySelector('.cr-document__virtual-flow');
      const txt = flow ? flow.innerText : '';
      const users = document.querySelectorAll('.cr-frame--right').length;
      const asst = document.querySelectorAll('.cr-frame--left').length;
      return {
        len: txt.length, users, asst,
        empty: /暂无对话|No conversations|开始新对话/.test(document.body.innerText || ''),
        head: txt.slice(0, 120).replace(/\n+/g, ' | '),
      };
    });
    console.log(tag, JSON.stringify(s));
    return s;
  };

  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(9000);
  const a = await snap('直开  ');
  await p.screenshot({ path: 'shot_hist_open.png' });

  await p.reload({ waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(9000);
  const c = await snap('刷新  ');
  await p.screenshot({ path: 'shot_hist_reload.png' });

  // 续发
  const ed = await p.$('[contenteditable="true"]');
  if (ed) {
    await ed.click();
    await p.keyboard.type('再用一句话总结瑞利散射的结论。续' + Date.now().toString(36), { delay: 5 });
    await p.waitForTimeout(250);
    await p.keyboard.press('Enter');
    for (let i = 0; i < 40; i++) {
      await p.waitForTimeout(500);
      const st = await p.evaluate(() => ({
        s: !!document.querySelector('.cr-collapse--streaming'),
        pr: /已处理\s*\d+s/.test(document.body.innerText || ''),
      }));
      if (!st.s && !st.pr) break;
    }
    await p.waitForTimeout(1200);
    await snap('续发后');
    await p.screenshot({ path: 'shot_hist_turn2.png' });
  } else console.log('no composer');
  await b.close();
})();

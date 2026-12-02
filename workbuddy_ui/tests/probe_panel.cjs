/** 诊断右侧详情面板：打开后 dump 面板 DOM 结构 + 文本，再点「查看工作空间」对比。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const CID = process.argv[2] || '20835792586250365';
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1500, height: 950 } })).newPage();
  const net = [];
  p.on('response', async r => {
    if (/artifacts|filesystem\.Filesystem/.test(r.url())) {
      let t = ''; try { t = (await r.text()).slice(0, 160); } catch (e) { t = ''; }
      net.push(r.status() + ' ' + r.url().replace('http://127.0.0.1:8900', '') + ' :: ' + t);
    }
  });
  p.on('console', m => { const t = m.text(); if (/artifact|Artifact/i.test(t)) net.push('LOG ' + t.slice(0, 200)); });

  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(11000);
  await p.keyboard.press('Control+Shift+B');
  await p.waitForTimeout(2500);

  const dumpPanel = async (tag) => {
    const d = await p.evaluate(() => {
      // 详情面板通常是页面最右侧的固定容器
      const all = [...document.querySelectorAll('aside, [class*="detail"], [class*="Detail"], [class*="artifact"], [class*="Artifact"]')];
      const panel = all.sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0];
      return {
        found: !!panel,
        cls: panel ? panel.className : '',
        text: (panel ? panel.innerText : '').replace(/\n+/g, ' | ').slice(0, 600),
        html: panel ? panel.outerHTML.replace(/></g, '>\n<').slice(0, 2500) : '',
      };
    });
    console.log('#### ' + tag + ' found=' + d.found + ' cls=' + d.cls);
    console.log('TEXT: ' + d.text);
    if (process.env.DUMP_HTML) console.log('HTML:\n' + d.html);
  };
  await dumpPanel('面板初始');
  await p.screenshot({ path: 'shot_panel_init.png' });

  const ws = await p.$('text=查看工作空间');
  if (ws) { const box = await ws.boundingBox(); if (box) { await p.mouse.click(box.x + box.width / 2, box.y + box.height / 2); await p.waitForTimeout(3000); } }
  await dumpPanel('点查看工作空间后');
  await p.screenshot({ path: 'shot_panel_ws.png' });
  console.log('NET:\n' + net.filter(x => /artifacts/i.test(x)).join('\n'));
  await b.close();
})();

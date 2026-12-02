/** 打开右侧面板 → 点「查看工作空间」→ 检查文件树是否列出产物文件；并抓面板内所有文本节点。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const CID = process.argv[2] || '20835792583812173';
(async () => {
  const b = await chromium.launch({ headless: true });
  const p = await (await b.newContext({ viewport: { width: 1500, height: 950 } })).newPage();
  const net = [];
  p.on('response', async r => {
    if (/artifacts|filesystem\.Filesystem/.test(r.url())) {
      let t = ''; try { t = (await r.text()).slice(0, 200); } catch (e) { t = ''; }
      net.push(r.status() + ' ' + r.url().replace('http://127.0.0.1:8900', '') + ' :: ' + t);
    }
  });
  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(11000);
  await p.keyboard.press('Control+Shift+B');
  await p.waitForTimeout(2000);

  const dump = async (tag) => {
    const d = await p.evaluate(() => {
      const texts = [];
      document.querySelectorAll('button,a,[role="button"],li,div').forEach(n => {
        const t = (n.innerText || '').trim();
        if (t && t.length < 40 && /产物|工作空间|\.txt|打开|文件/.test(t)) texts.push(t.replace(/\n/g, ' '));
      });
      return [...new Set(texts)].slice(0, 25);
    });
    console.log(tag, JSON.stringify(d));
  };
  await dump('面板初始:');

  for (const lab of ['查看工作空间', '工作空间', '产物']) {
    const el = await p.$(`text=${lab}`);
    if (el) {
      const box = await el.boundingBox();
      if (box) {
        await p.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
        await p.waitForTimeout(2500);
        console.log('clicked ' + lab);
        await dump('点击后[' + lab + ']:');
      }
    }
  }
  console.log('NET', JSON.stringify(net, null, 1));
  await p.screenshot({ path: 'shot_art_tree.png' });
  await b.close();
})();

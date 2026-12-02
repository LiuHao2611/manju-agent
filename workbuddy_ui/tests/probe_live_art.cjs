/** 新建会话 live e2e：发"输出文件"指令 → 校验 ①落盘 ②正文出现可点击下载链接 ③右侧面板自动列出文件。
 *  不污染用户既有会话（从首页新建）。
 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const ASK = process.argv[2] || '用不超过50字写一首关于秋天的现代短诗，最终输出txt文件给我';
(async () => {
  const b = await chromium.launch({ headless: true });
  const ctx = await b.newContext({ viewport: { width: 1500, height: 950 }, acceptDownloads: true });
  const p = await ctx.newPage();
  const ev = [];
  p.on('console', m => { const t = m.text(); if (/FILE_MATERIALIZE|artifact/i.test(t)) ev.push('LOG ' + t.slice(0, 160)); });
  p.on('pageerror', e => ev.push('PAGEERR ' + String(e).slice(0, 120)));

  await p.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(5000);

  // 找输入框
  let box = await p.$('textarea, [contenteditable="true"], [role="textbox"]');
  if (!box) { console.log('NO COMPOSER'); await p.screenshot({ path: 'shot_live_noComposer.png' }); await b.close(); return; }
  await box.click();
  await box.fill(ASK).catch(async () => { await p.keyboard.type(ASK); });
  await p.keyboard.press('Enter');
  console.log('sent:', ASK);

  let state = null;
  for (let i = 0; i < 40; i++) {              // 最多 ~120s
    await p.waitForTimeout(3000);
    state = await p.evaluate(() => {
      const list = document.querySelector('.cr-message-list__content') || document.body;
      const txt = list.innerText || '';
      const anchors = [...list.querySelectorAll('a[href*="api/session/artifacts/download"]')]
        .map(a => ({ text: (a.textContent || '').trim(), href: a.getAttribute('href') }));
      const el = document.querySelector('.sidebar-next, .detail-panel-container');
      return {
        hasNote: txt.includes('以下文件已保存') || txt.includes('已为你写入文件'),
        anchors,
        tail: txt.slice(-220),
        panelOpen: el ? Math.round(el.getBoundingClientRect().width) : 0,
        panelText: el ? (el.textContent || '').replace(/\s+/g, ' ').slice(0, 200) : '',
        url: location.pathname
      };
    });
    if (state.anchors.length) break;
  }
  console.log('=== STATE ===');
  console.log(JSON.stringify(state, null, 2));
  console.log('=== URL ===', state && state.url);
  // 磁盘
  const fs = require('fs');
  const cidm = (state.url || '').match(/conversation\/(\d+)/);
  if (cidm) {
    const d = 'app/stub_chat/' + cidm[1] + '/workspace';
    try { console.log('=== DISK ===', fs.readdirSync(d).join(', ')); } catch (e) { console.log('=== DISK === (none)'); }
  }
  console.log('=== EV ===\n' + ev.slice(-8).join('\n'));
  await p.screenshot({ path: 'shot_live_art.png' });
  await b.close();
})();

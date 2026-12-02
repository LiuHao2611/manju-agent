/** 端到端验证「本次会话产物」：接口命中 / 面板渲染 / 文件下载 / 提问输出文件后是否真落盘。
 *  用法： node probe_art.cjs <cid> [提问文本]
 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');
const fs = require('fs');
const CID = process.argv[2] || '20835792583812173';
const ASK = process.argv[3] || '';

(async () => {
  const b = await chromium.launch({ headless: true });
  const ctx = await b.newContext({ viewport: { width: 1500, height: 950 } });
  const p = await ctx.newPage();
  const net = [];
  p.on('response', async r => {
    const u = r.url();
    if (/api\/session\/artifacts|filesystem\.Filesystem\/(ListDir|ReadFile)/.test(u)) {
      let body = '';
      try { body = (await r.text()).slice(0, 300); } catch (e) { body = '[no-body]'; }
      net.push({ url: u.replace('http://127.0.0.1:8900', ''), status: r.status(), body });
    }
  });
  p.on('console', m => {
    const t = m.text();
    if (/artifact|Artifact|产物|listDirectory/i.test(t)) net.push({ console: t.slice(0, 240) });
  });

  await p.goto('http://127.0.0.1:8900/conversation/' + CID, { waitUntil: 'domcontentloaded' });
  await p.waitForTimeout(9000);

  // 打开右侧详情面板：官方快捷键 Ctrl+Shift+B（bundle 实证 toggle-artifacts），
  // 同时兜底点击顶栏「产物面板」按钮。
  await p.keyboard.press('Control+Shift+B');
  await p.waitForTimeout(2500);
  if (!(await p.evaluate(() => /本次会话产物|其他产物|空目录|工作空间/.test(document.body.innerText || '')))) {
    const btn = await p.evaluateHandle(() => {
      const cands = [...document.querySelectorAll('button,[role="button"]')];
      return cands.find(n => /artifact|产物/i.test((n.getAttribute('aria-label') || '') + (n.getAttribute('title') || '') + (n.innerText || '')));
    });
    if (btn && btn.asElement()) { await btn.asElement().click({ timeout: 2000 }).catch(() => { }); await p.waitForTimeout(2000); }
  }

  const before = await p.evaluate(() => {
    const t = document.body.innerText || '';
    return t.slice(0, 1200).replace(/\n+/g, ' | ');
  });
  console.log('=== 面板文本（前 1200 字） ===\n' + before);
  console.log('=== 网络/日志 ===\n' + JSON.stringify(net, null, 1));
  await p.screenshot({ path: 'shot_art_before.png' });

  // 若给了提问：发一条"输出文件"指令，验证模型是否产出文件块 + 是否落盘
  if (ASK) {
    const ta = await p.$('textarea, [contenteditable="true"], [role="textbox"]');
    if (ta) {
      await ta.click();
      await ta.fill(ASK).catch(async () => { await p.keyboard.type(ASK); });
      await p.keyboard.press('Enter');
      console.log('=== 已发送提问：' + ASK);
      await p.waitForTimeout(75000);
      const after = await p.evaluate(() => {
        const t = document.body.innerText || '';
        return t.slice(-1600).replace(/\n+/g, ' | ');
      });
      console.log('=== 回复尾部 ===\n' + after);
      await p.screenshot({ path: 'shot_art_after.png' });
    } else {
      console.log('=== 未找到输入框');
    }
  }
  await b.close();
})();

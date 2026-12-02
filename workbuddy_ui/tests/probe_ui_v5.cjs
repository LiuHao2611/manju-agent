/**
 * 抓取前端适配器生命周期日志（CloudAgentAdapter / AgentNewAdapter / session / replay），
 * 判定 setupSessionEventListeners 是否真的绑定、handleSessionUpdate 是否被调用。
 */
const path = require('path');
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

const URL = 'http://127.0.0.1:8900/';
const PROMPT = '用一句话说明什么是流式输出。' + Date.now();

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  const logs = [];
  page.on('console', m => logs.push({ t: Date.now(), type: m.type(), text: m.text() }));
  page.on('pageerror', e => logs.push({ t: Date.now(), type: 'pageerror', text: String(e) }));

  await page.goto(URL, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(6000);

  // 用应用自己的 composer 发消息（与用户操作一致）
  const editors = await page.$$('[contenteditable="true"]');
  let target = null;
  for (const el of editors) {
    const box = await el.boundingBox();
    if (box && box.width > 200) { target = el; break; }
  }
  if (!target) { console.log('NO_COMPOSER'); await browser.close(); return; }
  const t0 = Date.now();
  await target.click();
  await page.keyboard.insertText(PROMPT);
  await page.waitForTimeout(300);
  await page.keyboard.press('Enter');
  await page.waitForTimeout(35000);

  const fs = require('fs');
  fs.writeFileSync(path.join(__dirname, 'ui_logs.txt'), logs.map(l => `[${((l.t - t0) / 1000).toFixed(1)}s] ${l.type}: ${(l.text || '').replace(/\s+/g, ' ')}`).join('\n'), 'utf8');
  const re = /Adapter\]|Session|session|🐸|RT-DEBUG|replay|handleSessionUpdate|streamable|Invalid/i;
  const picked = logs.filter(l => re.test(l.text || '') && !/Product config cache/.test(l.text || ''));
  console.log('=== 生命周期日志（%d / 总 %d 条）===', picked.length, logs.length);
  picked.forEach(l => {
    const dt = ((l.t - t0) / 1000).toFixed(1);
    console.log(`[${dt}s] ${l.type}: ${(l.text || '').replace(/\s+/g, ' ').slice(0, 260)}`);
  });
  await browser.close();
})();

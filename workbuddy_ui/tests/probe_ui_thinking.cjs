/**
 * 浏览器端真机探针：真实页面发一条消息，逐秒抓 DOM，判定
 *   1) 「已处理 Ns / 等待云端响应」占位何时消失
 *   2) 深度思考折叠卡（.cr-reasoning / "深度思考"）何时出现、内容是否增长
 *   3) 正文是否逐字增长（而非一次性出现）
 *   4) console 是否有 SDK 校验/解析报错
 */
const path = require('path');
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

const URL = 'http://127.0.0.1:8900/';
const PROMPT = '请认真思考后回答：本地离线 AI 对话前端为什么看不到模型思考过程？给出 3 条原因。' + Date.now();

(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  const logs = [];
  page.on('console', m => logs.push({ type: m.type(), text: m.text().slice(0, 300) }));
  page.on('pageerror', e => logs.push({ type: 'pageerror', text: String(e).slice(0, 300) }));

  await page.goto(URL, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(6000);

  // 找输入框
  const editors = await page.$$('[contenteditable="true"]');
  console.log('contenteditable count =', editors.length);
  let target = null;
  for (const el of editors) {
    const box = await el.boundingBox();
    if (box && box.width > 200) { target = el; break; }
  }
  if (!target) {
    console.log('NO_COMPOSER');
    const html = await page.evaluate(() => document.body.innerText.slice(0, 800));
    console.log('BODY_TEXT:', html);
    await browser.close();
    return;
  }
  await target.click();
  await page.keyboard.insertText(PROMPT);
  await page.waitForTimeout(400);
  await page.keyboard.press('Enter');

  const t0 = Date.now();
  const timeline = [];
  for (let i = 0; i < 95; i++) {
    await page.waitForTimeout(1000);
    const snap = await page.evaluate(() => {
      const txt = document.body.innerText || '';
      const reasoningNodes = document.querySelectorAll('[class*="reasoning"]');
      let reasoningLen = 0;
      const samples = [];
      reasoningNodes.forEach(n => {
        const t = (n.innerText || '').trim();
        reasoningLen += t.length;
        if (samples.length < 2 && t) samples.push(t.slice(0, 60));
      });
      const hasThinkTitle = txt.includes('深度思考');
      const waiting = txt.includes('等待云端响应');
      const m = txt.match(/已处理\s*(\d+)s/);
      // 最后一条助手消息正文长度（粗略：取包含"WorkBuddy"之后的所有文本）
      const bubbles = document.querySelectorAll('[class*="agent"], [class*="assistant"]');
      let bodyLen = 0;
      bubbles.forEach(b => { bodyLen = Math.max(bodyLen, (b.innerText || '').length); });
      return {
        reasoningCards: reasoningNodes.length,
        reasoningLen,
        hasThinkTitle,
        waiting,
        elapsed: m ? Number(m[1]) : null,
        bodyLen,
        samples,
      };
    });
    timeline.push({ s: Math.round((Date.now() - t0) / 1000), ...snap });
    if (i === 4) await page.screenshot({ path: path.join(__dirname, 'ui_05s.png') });
    if (i === 14) await page.screenshot({ path: path.join(__dirname, 'ui_15s.png') });
    if (i === 34) await page.screenshot({ path: path.join(__dirname, 'ui_35s.png') });
    if (snap.waiting === false && snap.reasoningCards > 0 && i > 6) { /* 继续跑，观察增长 */ }
    if (i > 10 && !snap.waiting && snap.elapsed === null && snap.bodyLen > 0) break;
  }
  await page.screenshot({ path: path.join(__dirname, 'ui_end.png') });

  console.log('\n=== 逐秒时间线（去重相邻相同）===');
  let prev = '';
  for (const row of timeline) {
    const key = `${row.reasoningCards}|${row.reasoningLen}|${row.hasThinkTitle}|${row.waiting}|${row.bodyLen}`;
    if (key === prev) continue;
    prev = key;
    console.log(`t=${String(row.s).padStart(3)}s cards=${row.reasoningCards} thinkLen=${row.reasoningLen} title=${row.hasThinkTitle} waiting=${row.waiting} elapsed=${row.elapsed} bodyLen=${row.bodyLen} ${row.samples.join(' | ')}`);
  }
  const first = timeline[0] || {};
  const last = timeline[timeline.length - 1] || {};
  console.log('\n=== 判定 ===');
  console.log('首次出现 reasoning 卡:', (timeline.find(r => r.reasoningCards > 0) || {}).s, 's');
  console.log('waiting 占位消失于:', (timeline.find(r => !r.waiting) || {}).s, 's');
  console.log('思考内容增量:第一段', (timeline.find(r => r.reasoningLen > 0) || {}).reasoningLen, '→ 最终', last.reasoningLen);
  console.log('正文 bodyLen:', first.bodyLen, '→', last.bodyLen);

  const errs = logs.filter(l => l.type === 'error' || l.type === 'pageerror');
  console.log('\n=== console 错误（前 12 条）===');
  errs.slice(0, 12).forEach(e => console.log(' -', e.type, e.text));
  console.log('console 错误总数:', errs.length);

  await browser.close();
})();

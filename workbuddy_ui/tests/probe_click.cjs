/**
 * 真实鼠标点击侧栏会话 → 观察 loadSession 是否触发、ACP 方法序列、DOM 结果。
 * 用法：node tests/probe_click.cjs [秒]
 */
const path = require('path');
const fs = require('fs');
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

const SEC = parseInt(process.argv[2] || '25', 10);

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await (await browser.newContext({ viewport: { width: 1500, height: 950 } })).newPage();
  const logs = [];
  const t0 = Date.now();
  const st = () => ((Date.now() - t0) / 1000).toFixed(1) + 's';
  page.on('console', m => logs.push(`[${st()}] ${m.type()}: ${m.text()}`.slice(0, 420)));
  page.on('pageerror', e => logs.push(`[${st()}] PAGEERROR: ${e.message}`));

  const acp = [];
  page.on('request', r => {
    if (r.url().includes('/_acp/')) acp.push({ t: st(), m: r.method(), u: r.url().replace('http://127.0.0.1:8900', ''), body: (r.postData() || '').slice(0, 160) });
  });

  await page.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(7000);

  // 找到侧栏"最近"里的会话项：带 data-conversation-id 或列表结构
  const cand = await page.evaluate(() => {
    const els = Array.from(document.querySelectorAll('[data-conversation-id]'));
    return els.slice(0, 6).map((e, i) => {
      const r = e.getBoundingClientRect();
      return { i, id: e.getAttribute('data-conversation-id'), tag: e.tagName, cls: (e.className || '').toString().slice(0, 80), text: (e.innerText || '').slice(0, 40).replace(/\n/g, ' '), x: r.x + r.width / 2, y: r.y + r.height / 2, w: r.width, h: r.height };
    });
  });
  console.log('候选会话项:', JSON.stringify(cand, null, 1));

  const target = cand.find(c => c.w > 0 && c.h > 0) || cand[0];
  if (!target) { console.log('未找到会话项'); await browser.close(); return; }

  console.log('真实点击:', target.id, 'at', target.x, target.y);
  await page.mouse.click(target.x, target.y);
  await page.waitForTimeout(SEC * 1000);

  const dom = await page.evaluate(() => ({
    url: location.href,
    empty: (document.body.innerText || '').includes('暂无对话记录'),
    waiting: (document.body.innerText || '').includes('等待云端响应'),
    reasoning: document.querySelectorAll('.cr-reasoning').length,
    tail: (document.body.innerText || '').slice(-260).replace(/\n+/g, ' | '),
  }));
  console.log('DOM:', JSON.stringify(dom, null, 1));

  console.log('\n=== ACP 请求 ===');
  acp.slice(0, 30).forEach(r => console.log(`[${r.t}] ${r.m} ${r.u} ${r.body}`));

  console.log('\n=== 关键日志 ===');
  logs.filter(l => /loadSession|Session config|history|hydrate|sessions\.load|blocked|Initial session|createNewSession|Create new session|adapter/i.test(l)).slice(-40).forEach(l => console.log(l));

  fs.writeFileSync(path.join(__dirname, 'ui_click.txt'), JSON.stringify({ cand, dom, acp, logs }, null, 1), 'utf8');
  await browser.close();
})();

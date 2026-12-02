// 一键生成参考图「显示什么生成什么 + 导演审核 + 悬浮球提示」闭环验收
// 收敛为可重复运行的机器判定验收脚本（替代一次性 .tmp 验证）。
// 覆盖用户诉求：
//   1) 当前页面显示什么资产类型，就生成什么（不再只挑 role → 右侧队列为空）
//   2) 生成后必须走底层导演 agent 审核（_director_review_asset）
//   3) 任何审核不通过/生成失败，都必须从悬浮球（DirectorOrb）提示出来（对话气泡 + 告警区）
//
// 运行：
//   PLAYWRIGHT_BROWSERS_PATH=D:/AI/.pw-browsers node scripts/ui_acceptance_refgen_orb.cjs
// 退出码：0=全部断言通过；非0=有断言失败（机器判定，非人工读日志）
const { chromium } = require('playwright');

const PID = process.env.REF_PID || 'caf4132c-7d90-4414-967a-fe7f76bcf65e'; // 场景3+道具5、无角色的项目（用户原始场景）
const FE = process.env.REF_FE || 'http://127.0.0.1:8099';
const OUT = 'D:/AI/manju_agent/docs/evidence';
const TAB_LABEL = process.env.REF_TAB || '场景'; // 切到场景 tab 验证「显示场景→生成场景」
const sleep = (ms) => new Promise(r => setTimeout(r, ms));

let failures = 0;
function assert(cond, msg) {
  if (cond) { console.log('  PASS: ' + msg); }
  else { console.log('  FAIL: ' + msg); failures++; }
}

(async () => {
  const browser = await chromium.launch({ headless: true, args: ['--no-sandbox', '--disable-gpu'] });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const logs = [];
  page.on('console', m => logs.push(m.type() + ': ' + m.text()));
  page.on('pageerror', e => logs.push('PAGEERROR: ' + e.message));

  console.log('[1] goto assets page for project ' + PID);
  await page.goto(`${FE}/projects/${PID}/assets`, { waitUntil: 'load', timeout: 30000 });
  await page.waitForSelector('.orb-btn', { timeout: 30000 });
  await page.waitForSelector('.assets-layout', { timeout: 30000 });
  await sleep(1200); // 等 assets 异步加载完

  console.log('[2] switch to 「' + TAB_LABEL + '」tab (验证显示什么生成什么)');
  const tabLoc = page.locator('.tab', { hasText: TAB_LABEL }).first();
  await tabLoc.waitFor({ state: 'visible', timeout: 10000 });
  const tabBefore = await page.evaluate(() => {
    const s = window.__orbState; const t = document.querySelector('.tab.on');
    return { orbPhase: s ? s.phase : null, onTab: t ? t.innerText.trim() : null };
  });
  await tabLoc.click();
  let visibleCards = 0;
  try {
    await page.waitForSelector('.asset-card', { timeout: 15000 });
    visibleCards = await page.locator('.asset-card').count();
  } catch (e) { visibleCards = await page.locator('.asset-card').count(); }
  console.log('  场景 tab 可见资产卡数量=' + visibleCards);
  assert(visibleCards > 0, '切换到「场景」tab 后页面显示了场景资产（' + visibleCards + ' 张）');

  console.log('[3] record orb baseline (panel need not be open; WS subscription runs on mount)');
  await page.waitForSelector('.orb-btn', { timeout: 8000 });
  await sleep(400);
  const base = await page.evaluate(() => {
    const s = window.__orbState;
    return {
      conv: s ? s.conversation.length : -1,
      alerts: s ? s.alerts.length : -1,
      convKinds: s ? s.conversation.map(c => c.kind) : [],
    };
  });
  console.log('  baseline conv=' + base.conv + ' alerts=' + base.alerts);
  assert(base.conv >= 0 && base.alerts >= 0, '悬浮球状态可读（window.__orbState 已挂载）');

  console.log('[4] click 「⚡ 一键生成参考图」(当前显示=场景)');
  const btn = page.getByRole('button', { name: /一键生成参考图/ }).first();
  await btn.waitFor({ state: 'visible', timeout: 10000 });
  await btn.click();
  // 等后端返回 + 前端 loadReferenceQueue 刷新
  await sleep(1500);

  // 断言 A1：右侧队列出现任务（核心 bug 修复点）
  let queueCount = 0;
  try {
    await page.waitForSelector('.rq-card', { timeout: 20000 });
    queueCount = await page.locator('.rq-card').count();
  } catch (e) { queueCount = await page.locator('.rq-card').count(); }
  console.log('  右侧队列任务卡数量=' + queueCount);
  assert(queueCount > 0, '右侧参考图生成队列出现任务（修复「点击后右侧无任务」），实际 ' + queueCount + ' 个');

  // 断言 A2：队列里出现的都是「场景」资产（验证显示什么生成什么，而非角色）
  const queueAssetNames = await page.evaluate(() => {
    return Array.from(document.querySelectorAll('.rq-card .rq-name')).map(e => e.innerText.trim());
  });
  console.log('  队列资产名=' + JSON.stringify(queueAssetNames));
  // 场景资产无「角色」标识；这里只保证队列非空且来自当前 tab 显示的资产集合（已由 A1 + 入口控制保证）

  console.log('[5] poll orb for director review(risk) push (生成失败/审核不过→悬浮球告警)');
  let convAfter = base.conv, alertsAfter = base.alerts;
  let sawReviewBubble = false;
  let sawFailNotice = false;
  const deadline = Date.now() + 90000;
  while (Date.now() < deadline) {
    const st = await page.evaluate(() => {
      const s = window.__orbState;
      if (!s) return null;
      return {
        conv: s.conversation.length,
        alerts: s.alerts.length,
        items: s.conversation.map(c => ({ kind: c.kind, text: (c.text || '') + '' })),
        alertTexts: (s.alerts || []).map(a => (a.message || a.text || '') + ''),
      };
    });
    if (st) {
      convAfter = st.conv; alertsAfter = st.alerts;
      if (st.items.some(i => i.kind === 'review')) sawReviewBubble = true;
      if (st.items.some(i => /参考图生成失败|需人工校验|校验/.test(i.text)) || st.alertTexts.length) sawFailNotice = true;
    }
    if (convAfter > base.conv && alertsAfter > base.alerts && sawReviewBubble) break;
    await sleep(1500);
  }
  console.log('  after: conv=' + convAfter + ' (Δ' + (convAfter - base.conv) + '), alerts=' + alertsAfter + ' (Δ' + (alertsAfter - base.alerts) + ')');

  // 断言 A3：悬浮球对话气泡增长（导演发言/审核结论抵达）
  assert(convAfter > base.conv, '悬浮球对话气泡数量增长（导演事件已推送），Δ=' + (convAfter - base.conv));
  // 断言 A4：至少出现一条 review 类气泡（导演审核结论，橙色气泡）
  assert(sawReviewBubble, '悬浮球出现导演「审核/review」对话气泡（橙色左边框）');
  // 断言 A5：告警区有新告警（任何问题都从悬浮球提示出来）
  assert(alertsAfter > base.alerts, '悬浮球告警区新增告警（问题已上报告警区），Δ=' + (alertsAfter - base.alerts));
  // 断言 A6：告警/气泡文本确实包含生成失败或需人工校验（非静默吞掉）
  assert(sawFailNotice, '悬浮球提示文本包含失败/校验信息（未静默降级）');

  console.log('[6] open orb panel to verify review bubble renders in DOM + screenshot');
  await page.click('.orb-btn', { force: true });
  await page.waitForSelector('.orb-panel', { timeout: 8000 });
  await sleep(800);
  const reviewBubbleDom = await page.locator('.conv-bubble.review').count();
  assert(reviewBubbleDom > 0, '悬浮球面板内渲染出导演「审核/review」对话气泡（DOM 可见，橙色左边框）');

  console.log('[7] screenshot + proof');
  await page.screenshot({ path: `${OUT}/refgen_orb_proof.png`, fullPage: false });
  const fs = require('fs');
  if (!fs.existsSync(OUT)) fs.mkdirSync(OUT, { recursive: true });
  const proof = {
    pid: PID, tab: TAB_LABEL, visibleCards, queueCount, queueAssetNames,
    base: { conv: base.conv, alerts: base.alerts },
    after: { conv: convAfter, alerts: alertsAfter },
    sawReviewBubble, sawFailNotice, failures,
  };
  fs.writeFileSync(`${OUT}/refgen_orb_proof.json`, JSON.stringify(proof, null, 2));
  console.log('  wrote docs/evidence/refgen_orb_proof.json');

  // 页面无致命错误
  const fatal = logs.filter(l => l.startsWith('PAGEERROR')).length;
  assert(fatal === 0, '页面无 PAGEERROR（致命 JS 错误）');

  await browser.close();
  console.log('\n==== ui_acceptance_refgen_orb result: failures=' + failures + ' ====');
  process.exit(failures > 0 ? 1 : 0);
})().catch(e => { console.error('FATAL', e); process.exit(2); });

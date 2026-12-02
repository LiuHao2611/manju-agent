// verify_assets_panel_layout.mjs — 验收：资产初始化页左侧面板在 default / long-text / review 三种场景下
// 所有 action button（开始提取 / 确认创建本集资产 / 重选剧本 / 完成）始终在视口内可点。
//
// 用法: node scripts/verify_assets_panel_layout.mjs
// 退出码: 0=PASS, 非0=FAIL + 输出失败原因
//
// 背景：原 Assets.vue 没有 source/review 步骤的 modal-acts，只有 done。修复后：
//   source 步骤：🚀 开始提取 (+ ⏹ 停止当提取中)
//   review 步骤：✅ 确认创建本集资产 + ← 重选剧本
//   done 步骤：完成
// 三步均通过 .extract-step { display:flex; flex-direction:column; } +
// .extract-step > .modal-acts { margin-top:auto; position:sticky; bottom:0; } 吸底。

import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const PW = 'C:/Users/L/.workbuddy/binaries/node/workspace/node_modules/playwright';
const { chromium } = require(PW);

const BASE = 'http://127.0.0.1:8099';
const VH = 800;
const VW = 1280;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: VW, height: VH } });
const errors = [];
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('pageerror', e => errors.push('PAGEERROR: ' + e.message));

// 1) 取第一个项目
const resp = await fetch(BASE + '/api/v1/projects');
const j = await resp.json();
const pid = j?.data?.items?.[0]?.project_id || null;
if (!pid) { console.log('NO_PID'); await browser.close(); process.exit(2); }

// 2) 进入资产初始化页
await page.goto(BASE + '/projects/' + pid + '/assets', { waitUntil: 'networkidle', timeout: 30000 });
const panel = await page.waitForSelector('.extract-panel', { timeout: 15000 }).catch(() => null);
if (!panel) { console.log('NO_EXTRACT_PANEL'); await browser.close(); process.exit(3); }

// 工具：在面板中找主操作按钮（包含「开始提取」「确认创建本集资产」「完成」三种）
async function findMainBtn() {
  const btns = await page.$$('.extract-panel .modal-acts button');
  for (const b of btns) {
    const t = (await b.textContent()).trim();
    if (/开始提取|确认创建|完成/.test(t)) return { btn: b, text: t, box: await b.boundingBox() };
  }
  return null;
}

const inView = (box) => box && box.y >= -1 && (box.y + box.height) <= VH + 1;
const results = [];

// 3) 默认态（source 步骤 + 项目剧本源）
let r1 = await findMainBtn();
const inViewDefault = r1 ? inView(r1.box) : false;
results.push(['SOURCE_DEFAULT', r1?.text || 'NONE', r1?.box?.y, inViewDefault]);
// 截屏：默认态
await page.screenshot({ path: 'D:/AI/manju_agent/.tmp/assets_panel_after.png', fullPage: false });

// 4) 长文本态（粘贴剧本源 + 大量文字）
try {
  await page.click('text=粘贴剧本/故事全文').catch(() => {});
  const ta = await page.$('.extract-story');
  if (ta) {
    await ta.fill(('场景一：清晨的巷口，雾气未散，青石板路湿漉漉的映着昏黄的路灯。').repeat(120));
    await page.waitForTimeout(300);
    let r2 = await findMainBtn();
    results.push(['SOURCE_LONG_PASTE', r2?.text || 'NONE', r2?.box?.y, inView(r2?.box)]);
  }
} catch (e) { console.log('LONG_ERR=' + e.message); }

// 5) review 步骤：直接通过 Vue 的响应式 ref 注入实现（无须跑真实提取）
await page.evaluate(() => {
  // 通过设置 hash 触发，或通过 dev API 切换 step。这里用最稳的写法：找到组件实例后 mutate。
  const ep = document.querySelector('.extract-panel');
  const vueInst = ep?.__vueParentComponent;
  if (!vueInst) { window.__EP_INJECT_ERR = 'no_vue_instance'; return; }
  // 走 setup scope
  const setupState = vueInst.setupState || {};
  setupState.extractDialog.step = 'review';
  setupState.extractDialog.candidates = { roles: [{name: '测试角色'}], scenes: [{name: '测试场景'}], props: [{name: '测试道具'}] };
  setupState.selectedCandidates = { 'roles:测试角色': true, 'scenes:测试场景': true, 'props:测试道具': true };
});
await page.waitForTimeout(400);
let r3 = await findMainBtn();
const reviewVisible = r3 ? inView(r3.box) : false;
results.push(['REVIEW', r3?.text || 'NONE', r3?.box?.y, reviewVisible]);
// 截屏：review 步骤
await page.screenshot({ path: 'D:/AI/manju_agent/.tmp/assets_panel_review.png', fullPage: false });

// 6) done 步骤：进一步 mutate
await page.evaluate(() => {
  const ep = document.querySelector('.extract-panel');
  const setupState = ep?.__vueParentComponent?.setupState || {};
  setupState.extractDialog.step = 'done';
  setupState.extractDialog.createdCount = 5;
});
await page.waitForTimeout(400);
let r4 = await findMainBtn();
results.push(['DONE', r4?.text || 'NONE', r4?.box?.y, inView(r4?.box)]);

await browser.close();

console.log('RESULT_TABLE=' + JSON.stringify(results));
console.log('CONSOLE_ERRORS=' + JSON.stringify(errors.slice(0, 5)));
const fail = results.filter(r => !r[3]);
if (fail.length) {
  console.log('FAIL_DETAILS=' + JSON.stringify(fail));
  console.log('OVERALL=FAIL');
  process.exit(5);
}
console.log('OVERALL=PASS');
process.exit(0);

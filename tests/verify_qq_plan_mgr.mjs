// verify_qq_plan_mgr.mjs —— QQ 任务中心「计划管理 / 5 状态页签」前端验收
//   2026-09-12 建；2026-09-15 改版（用户要求：执行过的任务（成功或失败）都必须有页签可查）
// 改版点：
//   · 底部页签 排队/历史/计划 → 排队中 / 运行中 / 已完成 / 失败 / 已执行未完成（5 个）
//   · 草稿计划不再占页签，改为「📁 我的计划（草稿）」可折叠区块（默认收起）
//   · 计划行展示 计划名称 / 计划日期 / 定时日期 / 计划开始日期；展开为明细表，
//     明细列含 明细执行日期 / 执行完成日期 / 成功日期 / 失败日期
// 机器判定：断言 + 非零退出码（QQ_PLAN_MGR_OK / QQ_PLAN_MGR_FAIL）。
// 运行：node tests/verify_qq_plan_mgr.mjs
// 前置：前端已 build 且 8099 在跑（空状态为前端渲染，不依赖 bridge 重启即可验证 DOM/无报错）。
import { chromium } from 'playwright'
import fs from 'node:fs'
import path from 'node:path'

const BASE = process.env.QQ_BASE || 'http://127.0.0.1:8099/qq-bridge'
const OUT_DIR = 'D:/AI/manju_agent/tests/_artifacts'
fs.mkdirSync(OUT_DIR, { recursive: true })
let failures = 0
const ok = (cond, msg) => { if (cond) console.log('PASS', msg); else { console.log('FAIL', msg); failures++ } }

const browser = await chromium.launch()
const page = await browser.newPage()
// 加高视口：任务中心是「左队列列 + 右详情列」两栏，列高随视口变化，太矮会把列表压没
await page.setViewportSize({ width: 1440, height: 1100 })
const errs = []
page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()) })
page.on('pageerror', (e) => errs.push(String(e)))
// 不用 networkidle：任务中心会周期轮询 8080，网络永不 idle → 用 domcontentloaded +
// 显式等待目标元素（同样能保证页面已就绪，且不受轮询节奏影响）
await page.goto(BASE, { waitUntil: 'domcontentloaded' })
// /qq-bridge 默认不在任务视图，先切到「任务」Tab（QQBridgePanel 内）
await page.locator('button', { hasText: '任务' }).first().click()
await page.waitForSelector('.tc-tabs', { timeout: 15000 })
await page.waitForTimeout(600)

// 1. 5 个状态页签：名称与顺序
const TAB_LABELS = ['排队中', '运行中', '已完成', '失败', '已执行未完成']
const tabTexts = (await page.locator('.tc-tabs button').allTextContents()).map((t) => t.trim())
await ok(tabTexts.length === 5, `底部页签 5 个（实际 ${tabTexts.length}：${tabTexts.join(' / ')}）`)
for (let i = 0; i < TAB_LABELS.length; i++) {
  await ok(String(tabTexts[i] || '').startsWith(TAB_LABELS[i]),
    `第 ${i + 1} 个页签是「${TAB_LABELS[i]}」（实际「${tabTexts[i]}」）`)
}

// 2. 每个页签都能切换，且切完有「计划区块标题 + 计划行或空状态」
for (const label of TAB_LABELS) {
  await page.locator('.tc-tabs button', { hasText: label }).first().click()
  await page.waitForTimeout(300)
  const secTitle = (await page.locator('.tc-plan-sec').last().locator('.tc-plan-sec-head').innerText().catch(() => '')) || ''
  await ok(secTitle.length > 0, `切到「${label}」后计划区块有标题（${secTitle.split('\n')[0]}）`)
  const rows = await page.locator('.tc-batch').count()
  const empty = await page.locator('.tc-list .tc-empty').count()
  await ok(rows + empty >= 1, `「${label}」页签有内容（计划行 ${rows} / 空状态 ${empty}）`)
}

// 3. 草稿区：不占页签、默认收起、点开展示（标题 + 计划行或空状态）
await ok(await page.locator('.tc-drafts .tc-sec-toggle', { hasText: '我的计划（草稿）' }).count() === 1,
  '草稿折叠区块标题存在（且不属于页签）')
await ok(await page.locator('.tc-drafts .tc-draft').count() === 0, '草稿区默认收起（未展开不渲染草稿行）')
await page.locator('.tc-drafts .tc-sec-toggle').first().click()
await page.waitForTimeout(300)
const draftRows = await page.locator('.tc-drafts .tc-draft').count()
const draftEmpty = await page.locator('.tc-drafts .tc-empty').count()
await ok(draftRows + draftEmpty >= 1, `展开草稿区后有内容（计划行 ${draftRows} / 空状态 ${draftEmpty}）`)
await page.locator('.tc-queue').screenshot({ path: path.join(OUT_DIR, 'qq-task-center-drafts.png') })

// 4. 计划行结构：计划名称 + 4 个日期列 + 状态徽标
await page.locator('.tc-tabs button', { hasText: '已执行未完成' }).first().click()
await page.waitForTimeout(400)
const rows = page.locator('.tc-batch')
const rowCount = await rows.count()
if (rowCount > 0) {
  const r0 = rows.first()
  await ok((await r0.locator('.tc-batch-name').count()) === 1, '计划行有「计划名称」')
  const dateKeys = (await r0.locator('.tc-batch-dates i').allTextContents()).map((t) => t.trim())
  for (const d of ['计划日期', '定时日期', '计划开始日期', '执行完成日期']) {
    await ok(dateKeys.includes(d), `计划行含日期列「${d}」`)
  }
  await ok((await r0.locator('.tc-batch-state').count()) === 1, '计划行有状态徽标')

  // 5. 展开计划行 → 明细表含 4 个「单条」日期列（用户点名要的列）
  await r0.locator('.tc-batch-row').click()
  await page.waitForTimeout(800)
  const ths = (await page.locator('.tc-bi-table th').allTextContents()).map((t) => t.trim())
  for (const c of ['序号', '提示词', '明细执行日期', '执行完成日期', '成功日期', '失败日期', '状态']) {
    await ok(ths.includes(c), `明细表含列「${c}」`)
  }
  await page.locator('.tc-queue').screenshot({ path: path.join(OUT_DIR, 'qq-task-center-5tabs.png') })
} else {
  ok(true, '（当前「已执行未完成」页签没有计划行，跳过计划行/明细表结构断言）')
}

// 6. 无前端 JS 运行时错误（bridge 接口 404 属「bridge 未重启」环境依赖，非前端缺陷，已排除）
const realErrs = errs.filter((t) => !/Failed to load resource|status of 404|404 \(/i.test(t))
await ok(realErrs.length === 0, '无前端 JS 运行时错误: ' + JSON.stringify(realErrs.slice(0, 3)))

await browser.close()
console.log(failures === 0 ? 'QQ_PLAN_MGR_OK' : ('QQ_PLAN_MGR_FAIL (' + failures + ')'))
process.exit(failures === 0 ? 0 : 1)

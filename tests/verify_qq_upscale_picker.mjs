// verify_qq_upscale_picker.mjs —— QQ 任务中心「图片批量放大」计划端到端验收（2026-09-12）
//
// 覆盖：
//   1. 计划类型切换：生图计划 ↔ 图片批量放大（互斥、UI 跟随）
//   2. 图片选择器弹窗：历史网格加载、关键词筛选、空态、恢复
//   3. 多选交互：单击勾选、Shift+单击连选、Ctrl+A 全选筛选结果、清空
//   4. 浮动操作栏：已选 N + 加入计划 → 计划预览缩略图
//   5. 回归：切回「生图计划」JSON 文件入口还在
//
// 边界：不点「开始执行计划」（避免占真实 GPU）；后端执行链由
// qq_bridge/tests/test_queue_upscale.py 的 MockTransport 用例覆盖。
//
// 运行：cd D:\AI\manju_agent && node tests/verify_qq_upscale_picker.mjs
// 前置：8099（前端）+ 7788（主项目，需有含图历史任务）在跑。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
let failures = 0

function ok(cond, label, detail = '') {
  if (cond) {
    console.log(`  ✓ ${label}`)
  } else {
    failures++
    console.error(`  ✗ ${label}${detail ? ' —— ' + detail : ''}`)
  }
}

const browser = await chromium.launch()
const context = await browser.newContext({ viewport: { width: 1680, height: 950 } })
// 禁缓存：避免跑旧 bundle（本项目历史踩坑）
await context.route('**/*', async (route) => {
  const h = route.request().headers()
  await route.continue({ headers: { ...h, 'cache-control': 'no-cache' } })
})
const page = await context.newPage()

try {
  console.log('[1] 打开 /qq-bridge → 任务中心')
  await page.goto(`${BASE}/qq-bridge`, { waitUntil: 'domcontentloaded' })
  const tabTask = page.getByRole('button', { name: /任务中心/ }).first()
  await tabTask.waitFor({ state: 'visible', timeout: 15000 })
  await tabTask.click()
  await page.waitForSelector('.tc-plan', { timeout: 15000 })

  console.log('[2] 计划类型切换')
  const upRadio = page.locator('.tc-plan-kind .tc-radio', { hasText: '图片批量放大' })
  const t2iRadio = page.locator('.tc-plan-kind .tc-radio', { hasText: '生图计划' })
  ok(await upRadio.isVisible(), '「图片批量放大」类型选项存在')
  ok(await t2iRadio.isVisible(), '「生图计划」类型选项存在')
  await upRadio.click()
  await page.waitForSelector('button:has-text("从历史选择要放大的图片")', { timeout: 5000 })
  ok(true, '切换后出现「从历史选择图片」入口')
  ok(await page.locator('.tc-up-scale .el-select').first().isVisible(), '放大倍数选择器出现（2×/4×）')
  // 模板下拉（el-select，2026-09-13 由原生 select 换成 Element Plus）：点开数可选项
  // ＝默认项 + 导入的 custom 模板（异步拉取，故等待下拉项出现）
  await page.locator('.tc-up-scale .el-select').nth(1).click()
  await page.waitForSelector('.el-select-dropdown__item', { timeout: 8000 }).catch(() => {})
  const tplN = await page.locator('.el-select-dropdown:visible .el-select-dropdown__item').count()
  ok(tplN >= 2, `放大模板下拉可选（${tplN} 项，含「默认内置放大模型」）`)
  await page.keyboard.press('Escape')
  // 切回再切来（回归）
  await t2iRadio.click()
  await page.waitForSelector('.tc-plan-file input[type=file]', { state: 'attached', timeout: 5000 })
  ok(true, '切回生图计划：JSON 文件入口还在')
  await upRadio.click()

  console.log('[3] 打开图片选择器')
  await page.locator('button:has-text("从历史选择要放大的图片")').click()
  await page.waitForSelector('.pk-dialog', { timeout: 5000 })
  await page.waitForSelector('.pk-cell img', { timeout: 30000 })
  const cells = page.locator('.pk-cell')
  const n0 = await cells.count()
  ok(n0 > 0, `历史网格加载出 ${n0} 张图片`)
  const foot0 = await page.locator('.pk-count').innerText()
  ok(/已加载/.test(foot0) && /筛选后/.test(foot0), '底栏显示「已加载/筛选后」计数', foot0)

  console.log('[4] 关键词筛选 + 空态')
  await page.locator('.pk-kw').fill('__绝不匹配的词__')
  await page.waitForFunction(() => document.querySelectorAll('.pk-cell').length === 0, null, { timeout: 5000 })
  ok(await page.locator('.pk-empty').isVisible(), '无匹配时显示空态引导')
  await page.locator('.pk-kw').fill('')
  await page.waitForFunction((n) => document.querySelectorAll('.pk-cell').length === n, n0, { timeout: 5000 })
  ok(true, '清空关键词后恢复')

  console.log('[5] 多选交互：单击 / Shift 连选 / Ctrl+A / 清空')
  await cells.nth(0).click()
  await page.waitForSelector('.pk-bar.show', { timeout: 5000 })
  ok((await page.locator('.pk-bar b').innerText()) === '1', '单击勾选 → 浮动栏「已选 1」')
  await cells.nth(2).click({ modifiers: ['Shift'] })
  ok((await page.locator('.pk-bar b').innerText()) === '3', 'Shift+单击连选 1→3 → 已选 3')
  await cells.nth(1).click()
  ok((await page.locator('.pk-bar b').innerText()) === '2', '点击已选项 → 取消勾选（3→2）')
  await page.locator('.pk-mask').focus()
  await page.keyboard.press('Control+a')
  const filteredN = n0
  ok((await page.locator('.pk-bar b').innerText()) === String(filteredN),
    `Ctrl+A 全选筛选结果（${filteredN}）`)
  await page.locator('button:has-text("清空选择")').click()
  ok(!(await page.locator('.pk-bar.show').isVisible().catch(() => false)), '清空选择 → 浮动栏隐藏')

  console.log('[6] 加入计划 → 预览')
  await cells.nth(0).click()
  await cells.nth(3).click({ modifiers: ['Shift'] })
  const wantN = 4
  ok((await page.locator('.pk-bar b').innerText()) === String(wantN), `重选 4 张（0..3 连选）`)
  await page.locator('.pk-bar button:has-text("加入计划")').click()
  await page.waitForSelector('.pk-dialog', { state: 'detached', timeout: 5000 })
  ok(true, '加入计划后弹窗关闭')
  await page.waitForSelector('.tc-up-list .tc-up-item', { timeout: 5000 })
  const upN = await page.locator('.tc-up-list .tc-up-item').count()
  ok(upN === wantN, `放大计划预览 ${upN} 张（期望 ${wantN}）`)
  ok(await page.locator('.tc-plan-go').isEnabled(), '「开始执行计划」按钮已可用')
  ok(/统一 2×/.test(await page.locator('.tc-plan-prev-head').innerText()), '预览头显示统一倍数')

  console.log('[7] 预览清理与入口按钮文案')
  ok(/已选 4 张 · 点此修改/.test(await page.locator('.tc-plan-file-name').innerText()),
    '入口按钮显示已选数量')
  await page.locator('.tc-up-clear').click()
  await page.waitForSelector('.tc-up-list', { state: 'detached', timeout: 5000 })
  ok(true, '预览「清空」后计划清空')

  console.log('[8] 通道语义：放大计划不显示在线通道')
  ok(!(await page.locator('.tc-plan-channels').isVisible()), '放大类型下隐藏 本地/在线 通道选择（固定本地）')
  await t2iRadio.click()
  ok(await page.locator('.tc-plan-channels').isVisible(), '切回生图计划：通道选择恢复')

  console.log(failures === 0 ? '\nQQ_UPSCALE_PICKER_OK' : `\nFAILED: ${failures} 项未过`)
} catch (e) {
  failures++
  console.error('\n[EXCEPTION]', e.message)
  await page.screenshot({ path: 'tests/qq-upscale-picker-fail.png', fullPage: true }).catch(() => {})
} finally {
  await browser.close()
}
process.exit(failures === 0 ? 0 : 1)

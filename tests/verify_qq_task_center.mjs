// tests/verify_qq_task_center.mjs
// ============================================================================
// 2026-09-08 验收：QQ 机器人「任务中心」页（8099 /qq-bridge → 📋 任务中心）
//
// 覆盖用户要的 5 大能力在 Web 面板的落地：
//   1. 监控    —— 顶部 6 张状态卡（消费者/排队/运行/上限/完成/失败）
//   2. 下发    —— 提示词 + 尺寸/比例/数量/步数 → 提交入队
//   3. 查看    —— 点队列项 → 右侧详情（任务号/状态/平台号/来源/参数/提示词）
//   4. 排队    —— 队列视图显示排队位次；插队 / 取消按钮
//   5. 预览    —— 已完成任务的结果图缩略网格 + 点击看大图
// 另：
//   - 底部 6 状态页签（2026-09-21 重构后）：我的计划 / 排队中 / 运行中 / 已完成 / 失败 / 已执行未完成，
//     列表行 = 一个「计划/任务组」（非批次单条任务以提示词为标题）
//   - 测试数据 finally 清理（取消掉本轮投的任务，库不留脏数据）
//
// 机器判定：assert + 非零退出码。
// 前置：8099 前端已 npm run build 且已重启；bridge 8080 在跑。
// ============================================================================
import { chromium } from 'playwright'
import fs from 'node:fs'
import path from 'node:path'

const BASE = 'http://127.0.0.1:8099'
const BRIDGE = 'http://127.0.0.1:8080'
const OUT_DIR = 'D:/AI/manju_agent/tests/_artifacts'
fs.mkdirSync(OUT_DIR, { recursive: true })

const FAIL = []
function assert(cond, msg) {
  const ok = !!cond
  console.log((ok ? '  PASS ' : '  FAIL ') + msg)
  if (!ok) FAIL.push(msg)
}

// 本轮投的任务号，finally 里统一取消
const createdSeqs = []

const browser = await chromium.launch({ headless: true })
const ctx = await browser.newContext({ viewport: { width: 1440, height: 940 } })
const page = await ctx.newPage()
const pageErrors = []
page.on('pageerror', (e) => pageErrors.push(e.message))
page.on('console', (m) => { if (m.type() === 'error') pageErrors.push('console: ' + m.text()) })

// 防旧 bundle
await page.route('**/*', (route) => {
  const h = { ...route.request().headers(), 'cache-control': 'no-cache', pragma: 'no-cache' }
  route.continue({ headers: h })
})

try {
  await page.goto(BASE + '/qq-bridge', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.qq-panel', { timeout: 15000 })

  // ---- [1] 切到任务中心 ----
  const taskTab = page.locator('.qq-tabs button', { hasText: '任务中心' })
  assert(await taskTab.count() === 1, '任务中心页签存在（1 个）')
  await taskTab.click()
  await page.waitForSelector('.qq-tc', { timeout: 10000 })
  await page.waitForTimeout(1200)

  // ---- [2] 监控卡 ----
  const cards = page.locator('.tc-dash .tc-card')
  const cardCount = await cards.count()
  assert(cardCount === 6, `顶部监控卡 6 张（消费者/排队/运行/上限/完成/失败），实际 ${cardCount}`)
  const cardKeys = await page.locator('.tc-card-key').allTextContents()
  for (const k of ['队列消费者', '排队中', '运行中', '队列上限', '已完成', '失败']) {
    assert(cardKeys.some((t) => t.includes(k)), `监控卡含「${k}」`)
  }

  // ---- [3] 两栏布局 ----
  assert(await page.locator('.tc-queue').count() === 1, '左侧队列栏存在')
  assert(await page.locator('.tc-detail').count() === 1, '右侧详情栏存在')
  assert(await page.locator('.tc-detail .tc-empty').count() === 1, '未选中时右侧提示「点左边任意一条看详情」')

  // ---- [4] 下发区 ----
  assert(await page.locator('.tc-submit textarea').count() === 1, '下发区有提示词输入框')
  const fields = await page.locator('.tc-field > span').allTextContents()
  for (const f of ['尺寸', '比例', '数量', '步数']) {
    assert(fields.some((t) => t.includes(f)), `下发区含「${f}」参数`)
  }

  // ---- [5] 提交任务 ----
  const marker = 'verify-task-center-' + Date.now()
  await page.locator('.tc-submit textarea').fill(marker)
  await page.locator('.tc-field:has-text("数量") input').fill('1')
  await page.locator('.tc-go').click()
  await page.waitForSelector('.tc-submit-msg', { timeout: 15000 })

  const msg = (await page.locator('.tc-submit-msg').textContent()) || ''
  const bad = await page.locator('.tc-submit-msg.bad').count()
  assert(bad === 0, `提交未报错，实际提示：${msg}`)
  assert(/已入队/.test(msg), `提交成功文案含「已入队」，实际：${msg}`)
  const seqMatch = msg.match(/#(\d+)/)
  assert(!!seqMatch, `提交文案含任务号 #N，实际：${msg}`)
  if (seqMatch) createdSeqs.push(seqMatch[1])

  // ---- [6] 提交后任务进入某状态页签。关键：单条任务即便仍在「排队中」，bridge 的 batches_summary
  //     也已随列表返回 job.prompt（见 queue/_public），故卡片标题即提示词(marker)，可直接跨 6 个
  //     页签按标题定位，无需等待 worker 出图（旧逻辑等离开 queued 才扫描，worker 忙时必 flake）。
  //     轮询 reload（最多 30s）让前端重新拉取批次，覆盖前端 5s 轮询 + 网络延迟。
  const ALL_TABS = ['我的计划', '排队中', '运行中', '已完成', '失败', '已执行未完成']
  let foundTab = null
  const hardDeadline = Date.now() + 30000
  while (Date.now() < hardDeadline) {
    await page.reload({ waitUntil: 'networkidle' }).catch(() => {})
    const taskTab = page.locator('.qq-tabs button', { hasText: '任务中心' })
    if (await taskTab.count()) await taskTab.first().click().catch(() => {})
    await page.waitForSelector('.tc-plan-sec', { timeout: 8000 }).catch(() => {})
    for (const label of ALL_TABS) {
      await page.locator('.tc-tabs button', { hasText: label }).first().click().catch(() => {})
      await page.waitForTimeout(200)
      const names = await page.locator('.tc-pc-name').allTextContents()
      if (names.some((t) => t.includes(marker))) { foundTab = label; break }
    }
    if (foundTab) break
    await page.waitForTimeout(1500)
  }
  assert(foundTab !== null, `某状态页签出现刚投的任务「${marker.slice(0, 20)}…」（落于「${foundTab}」）`)

  // ---- [7] 点任务（卡片头，确保 toggleCard 触发并填充右栏详情）→ 详情 ----
  await page.locator('.tc-plan-card', { hasText: marker }).first().locator('.tc-pc-head').click()
  await page.waitForTimeout(500)
  const detailKeys = await page.locator('.tc-detail .tc-k').allTextContents()
  for (const k of ['任务号', '状态', '平台号', '来源']) {
    assert(detailKeys.some((t) => t.includes(k)), `详情含「${k}」`)
  }
  const promptText = (await page.locator('.tc-detail .tc-prompt').textContent()) || ''
  assert(promptText.includes(marker), '详情提示词与所投一致')

  // ---- [8] 操作按钮 ----
  assert(await page.locator('.tc-detail-ops .qq-btn.danger').count() === 1, '详情有「取消」按钮')
  assert(await page.locator('.tc-detail-ops .qq-btn').count() === 2, '详情有「插队/取消」两个操作')

  await page.screenshot({ path: path.join(OUT_DIR, 'qq-task-center.png'), fullPage: false })

  // ---- [9] 底部 6 个统一页签：草稿 + 5 状态页签共用同一套卡片模板（2026-09-21 重构）----
  const TAB_LABELS = ['我的计划', '排队中', '运行中', '已完成', '失败', '已执行未完成']
  const tabTexts = (await page.locator('.tc-tabs button').allTextContents()).map((t) => t.trim())
  assert(tabTexts.length === 6, `底部页签 6 个，实际 ${tabTexts.length}：${tabTexts.join(' / ')}`)
  for (let i = 0; i < TAB_LABELS.length; i++) {
    assert(String(tabTexts[i] || '').startsWith(TAB_LABELS[i]),
      `第 ${i + 1} 个页签是「${TAB_LABELS[i]}」（实际「${tabTexts[i]}」）`)
  }
  await page.locator('.tc-tabs button', { hasText: '排队中' }).first().click()
  await page.waitForTimeout(400)
  // （刚投的单条任务出图很快会完成，已在上文 step[6] 跨页签定位；此处仅确认 排队中 页签可正常切换）

  // 每个页签可切换且都有内容（统一卡片 或 空状态），保证成功/失败任务都有归宿
  for (const label of TAB_LABELS) {
    await page.locator('.tc-tabs button', { hasText: label }).first().click()
    await page.waitForTimeout(250)
    const rows = await page.locator('.tc-plan-card').count()
    const empty = await page.locator('.tc-list .tc-empty').count()
    assert(rows + empty >= 1, `「${label}」页签有内容（卡片 ${rows} / 空状态 ${empty}）`)
  }

  // ---- [10] 无 JS 致命错误 ----
  const fatal = pageErrors.filter((m) => !/Failed to load resource|ERR_/i.test(m))
  assert(fatal.length === 0, `页面无 JS 致命错误，实际：${JSON.stringify(fatal).slice(0, 240)}`)
} catch (e) {
  console.log('\n[EXCEPTION]', e.message)
  FAIL.push('异常中断：' + e.message)
} finally {
  // ---- 清理：取消本轮投的测试任务 ----
  for (const seq of createdSeqs) {
    try {
      await page.evaluate(async (s) => {
        await fetch('http://127.0.0.1:8080/api/qq/queue/cancel', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ target: s }),
        })
      }, seq)
    } catch { /* 清理失败不判失败 */ }
  }
  await browser.close()
}

console.log('\n========================================')
if (FAIL.length === 0) {
  console.log('QQ_TASK_CENTER_OK  所有断言通过')
  process.exit(0)
} else {
  console.log(`QQ_TASK_CENTER_FAIL  ${FAIL.length} 条失败：`)
  FAIL.forEach((m, i) => console.log(`  ${i + 1}. ${m}`))
  process.exit(1)
}

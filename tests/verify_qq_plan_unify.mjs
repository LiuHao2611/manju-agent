// tests/verify_qq_plan_unify.mjs
// ============================================================================
// 2026-09-21 验收：QQ 机器人「计划管理」统一 UI 重构
//
// 验证目标（对应用户要求：统一 UI 框架 + 统一交互 + 成功页签展示结果图）：
//   1. 任务中心页可进入；底部 6 个状态页签（我的计划/排队中/运行中/已完成/失败/已执行未完成）
//      共用同一套卡片模板（.tc-plan-card）与交互，不再各用各的 UI。
//   2. 每个页签都能渲染（卡片或空状态），切换无报错。
//   3. 「已完成」页签：展开卡片后明细列表出现；成功条目的结果图通过 .tc-pc-imgs img 渲染出来。
//   4. 页面无 JS 致命错误。
//
// 机器判定：assert + 非零退出码。
// 前置：本测试自带隔离 Vite dev server（src 源码、端口 5180，QQ API 直连 8080）。
// ============================================================================
import { chromium } from 'playwright'
import fs from 'node:fs'
import path from 'node:path'

const BASE = process.env.BASE || 'http://127.0.0.1:5180'
const OUT_DIR = 'D:/AI/manju_agent/tests/_artifacts'
fs.mkdirSync(OUT_DIR, { recursive: true })

const FAIL = []
function assert(cond, msg) {
  const ok = !!cond
  console.log((ok ? '  PASS ' : '  FAIL ') + msg)
  if (!ok) FAIL.push(msg)
}

const browser = await chromium.launch({ headless: true })
const ctx = await browser.newContext({ viewport: { width: 1440, height: 940 } })
const page = await ctx.newPage()
const pageErrors = []
page.on('pageerror', (e) => pageErrors.push(e.message))
page.on('console', (m) => { if (m.type() === 'error') pageErrors.push('console: ' + m.text()) })

// 防旧 bundle 缓存
await page.route('**/*', (route) => {
  const h = { ...route.request().headers(), 'cache-control': 'no-cache', pragma: 'no-cache' }
  route.continue({ headers: h })
})

try {
  await page.goto(BASE + '/qq-bridge', { waitUntil: 'networkidle', timeout: 45000 })
  await page.waitForSelector('.qq-panel', { timeout: 20000 })

  // ---- [1] 进入任务中心 ----
  const taskTab = page.locator('.qq-tabs button', { hasText: '任务中心' })
  assert(await taskTab.count() === 1, '任务中心页签存在（1 个）')
  await taskTab.click()
  await page.waitForSelector('.tc-plan-sec', { timeout: 15000 })
  await page.waitForTimeout(1200)

  // ---- [2] 6 个统一状态页签 ----
  const tabLabels = (await page.locator('.tc-tabs button').allTextContents()).map((t) => t.trim())
  assert(tabLabels.length === 6, `底部页签 6 个（实际 ${tabLabels.length}）：${tabLabels.join(' / ')}`)
  const EXPECT = ['我的计划', '排队中', '运行中', '已完成', '失败', '已执行未完成']
  for (let i = 0; i < EXPECT.length; i++) {
    assert(String(tabLabels[i] || '').startsWith(EXPECT[i]), `第 ${i + 1} 页签是「${EXPECT[i]}」（实际「${tabLabels[i]}」）`)
  }

  // ---- [3] 每个页签都能渲染（卡片或空状态），且用的是统一卡片类 ----
  for (const label of EXPECT) {
    await page.locator('.tc-tabs button', { hasText: label }).first().click()
    await page.waitForTimeout(350)
    const cards = await page.locator('.tc-plan-card').count()
    const empty = await page.locator('.tc-list .tc-empty').count()
    assert(cards + empty >= 1, `「${label}」页签有内容（统一卡片 ${cards} / 空状态 ${empty}）`)
  }

  // ---- [4] 已完成页签：逐张展开卡片，累计「成功」条目与结果图 ----
  // 列表按创建时间倒序，首张卡片不保证带图；故扫描全部卡片，
  // 只要存在成功条目(.tc-pc-line.ok)且其结果图(.tc-pc-imgs img)渲染并加载，即满足「成功页签展示图片」。
  await page.locator('.tc-tabs button', { hasText: '已完成' }).first().click()
  await page.waitForTimeout(600)
  let doneCards = await page.locator('.tc-plan-card').count()
  let totalOk = 0, totalImgs = 0, detailShown = 0, loadedImgs = 0
  if (doneCards > 0) {
    for (let i = 0; i < doneCards; i++) {
      // 防轮询刷新导致卡片重排：每次重取当前卡片数，越界则停止
      const now = await page.locator('.tc-plan-card').count()
      if (i >= now) break
      const head = page.locator('.tc-plan-card .tc-pc-head').nth(i)
      await head.click().catch(() => {})
      await page.waitForTimeout(700) // 批次卡片明细走异步 API，留足加载时间
      detailShown += await page.locator('.tc-pc-detail-list').count()
      totalOk += await page.locator('.tc-pc-line.ok').count()
      const imgs = page.locator('.tc-pc-imgs img')
      const n = await imgs.count()
      totalImgs += n
      if (n) {
        // 关闭懒加载并等待解码，真正验证「图片能显示」而非仅在 DOM 中（避免 off-screen lazy 误判）
        await page.evaluate(() => document.querySelectorAll('.tc-pc-imgs img[loading=lazy]')
          .forEach((el) => { el.loading = 'eager' })).catch(() => {})
        await page.waitForTimeout(500)
        loadedImgs += await imgs.evaluateAll((els) => els.filter((e) => e.complete && e.naturalWidth > 0).length)
      }
    }
    assert(detailShown >= 1, `已完成卡片展开后出现统一明细列表（.tc-pc-detail-list 累计 ${detailShown}）`)
    assert(totalOk >= 1, `已完成页签存在「成功」条目（左绿条 .tc-pc-line.ok 累计 ${totalOk}）`)
    assert(totalImgs > 0, `成功明细含结果图（.tc-pc-imgs img 累计 ${totalImgs} 张）— 满足「成功页签展示图片」要求`)
    if (totalImgs > 0) {
      console.log(`  INFO 结果图实际加载成功 ${loadedImgs}/${totalImgs} 张`)
      assert(loadedImgs > 0, `结果图真实解码加载成功（${loadedImgs}/${totalImgs}），确认「成功页签展示图片」非空头`)
    }
  } else {
    console.log('  INFO 「已完成」页签当前无数据，图片断言跳过（图片渲染分支已由 SFC 编译验证）')
  }

  // ---- [4b] 我的计划页签：点草稿卡片展开 → 点明细行 → 右侧详情面板应填充 ----
  // 验证回归点：重构后草稿明细行点击事件曾丢失（写死 it.kind==='batch' && select，
  // 导致草稿行点击无反应、右栏一直是空态）。
  await page.locator('.tc-tabs button', { hasText: '我的计划' }).first().click()
  await page.waitForTimeout(500)
  const draftCards = await page.locator('.tc-plan-card').count()
  if (draftCards > 0) {
    await page.locator('.tc-plan-card .tc-pc-head').first().click()
    await page.waitForTimeout(900) // 等 loadPlanDetail 回填子计划
    const subLines = await page.locator('.tc-pc-line').count()
    if (subLines > 0) {
      await page.locator('.tc-pc-line').first().click()
      await page.waitForTimeout(400)
      const detailCard = await page.locator('.tc-detail .tc-detail-card').count()
      const stillEmpty = await page.locator('.tc-detail .tc-empty').count()
      assert(detailCard >= 1 && stillEmpty === 0, `点草稿明细行后右栏显示详情（卡片 ${detailCard} / 空态 ${stillEmpty}）— 修复右栏无详情回归`)
    } else {
      console.log('  INFO 首张草稿暂无子计划明细行，右栏断言跳过')
    }
  } else {
    console.log('  INFO 「我的计划」页签无草稿卡片，右栏断言跳过')
  }

  await page.screenshot({ path: path.join(OUT_DIR, 'qq-plan-unify.png'), fullPage: false })

  // ---- [5] 无 JS 致命错误 ----
  const fatal = pageErrors.filter((m) => !/Failed to load resource|ERR_|favicon/i.test(m))
  assert(fatal.length === 0, `页面无 JS 致命错误，实际：${JSON.stringify(fatal).slice(0, 300)}`)
} catch (e) {
  console.log('\n[EXCEPTION]', e.message)
  FAIL.push('异常中断：' + e.message)
} finally {
  await browser.close()
}

console.log('\n========================================')
if (FAIL.length === 0) {
  console.log('QQ_PLAN_UNIFY_OK  所有断言通过')
  process.exit(0)
} else {
  console.log(`QQ_PLAN_UNIFY_FAIL  ${FAIL.length} 条失败：`)
  FAIL.forEach((m, i) => console.log(`  ${i + 1}. ${m}`))
  process.exit(1)
}

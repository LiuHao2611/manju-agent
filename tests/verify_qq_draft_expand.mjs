// 验证：我的计划（草稿）卡片 反复展开/收起，明细不再卡在「加载中…」
//
// 背景：2026-09-22 用户实测 —— 第 1 次展开显示「加载中」、第 2 次正常、第 3 次又卡「加载中」。
// 根因：QQTaskCenter.vue 旧 togglePlanExpand 自带「有数据就当折叠」的 toggle 语义，与
//       openKey 驱动的展开/收起冲突：已加载过的计划再次展开时误入折叠分支，把缓存删掉
//       且不重新拉取，而 openKey 已指向该卡 → 明细永远停在「加载中…」。
// 修复后行为：有缓存 → 立即展示明细（无加载闪烁）；无缓存 → 拉取后展示；失败 → 错误态（可重试）。
//
// 运行：node tests/verify_qq_draft_expand.mjs   （默认打线上 8099，可用 BASE=... 覆盖）
// 注意：不能用 waitUntil:'networkidle'（HardwareMonitor 1s 轮询永不空闲，见 tests/verify_qq_task_center.mjs 教训）。
import { chromium } from 'playwright'

const BASE = process.env.BASE || 'http://127.0.0.1:8099'
const CYCLES = 4
const PASS = [], FAIL = []
const check = (name, ok, extra = '') => {
  console.log(`${ok ? '  PASS' : '  FAIL'}  ${name}${extra ? ' — ' + extra : ''}`)
  ;(ok ? PASS : FAIL).push(name)
}
const fatalErrors = []

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
page.on('pageerror', (e) => fatalErrors.push(String(e)))

try {
  await page.goto(BASE + '/qq-bridge', { waitUntil: 'domcontentloaded', timeout: 30000 })
  await page.waitForSelector('.qq-panel', { timeout: 15000 })
  await page.locator('.qq-tabs button', { hasText: '任务中心' }).first().click()
  await page.waitForSelector('.qq-tc', { timeout: 10000 })
  await page.locator('.tc-tabs button', { hasText: '我的计划' }).first().click()
  await page.waitForFunction(() => document.querySelectorAll('.tc-plan-card').length > 0, null, { timeout: 15000 })
  check('任务中心 → 我的计划 页签渲染出草稿卡片', true)
  // 卡片操作栏不应再有「下发」入口（已删除，仅明细展开后可见）
  const cardXiafa = await page.locator('.tc-plan-card .tc-pc-actions button', { hasText: '下发' }).count()
  check('卡片操作栏已无「下发」按钮（仅明细展开后可见）', cardXiafa === 0)

  // 选「条数最多」的草稿卡作为样本（保证明细非空，缓存路径断言才有意义）
  const counts = await page.$$eval('.tc-plan-card', (els) => els.map((el) => {
    const m = el.textContent.match(/(\d+)\s*条/)
    return m ? +m[1] : 0
  }))
  let idx = counts.indexOf(Math.max(...counts))
  const expectLines = counts[idx] > 0
  const head = page.locator('.tc-plan-card .tc-pc-head').nth(idx)
  console.log(`  INFO 样本卡 #${idx}，标称 ${counts[idx]} 条`)

  for (let i = 1; i <= CYCLES; i++) {
    const t0 = Date.now()
    await head.click()
    await page.waitForSelector('.tc-plan-card .tc-pc-detail', { timeout: 8000 })
    // 明细必须从「加载中」收敛到终态（列表 / 暂无 / 错误），不许永远停在加载中
    await page.waitForFunction(() => {
      const d = document.querySelector('.tc-plan-card .tc-pc-detail')
      if (!d) return false
      if (d.querySelector('.tc-pc-detail-loading.bad')) return true
      if (/暂无明细/.test(d.textContent || '')) return true
      return d.querySelectorAll('.tc-pc-detail-list .tc-pc-line').length > 0
    }, null, { timeout: 12000 })
    const ms = Date.now() - t0
    const lines = await page.locator('.tc-plan-card .tc-pc-detail-list .tc-pc-line').count()

    if (i === 1) {
      check(`第 1 次展开：明细收敛非卡死（${ms}ms，${lines} 行）`, lines > 0 || /暂无明细|加载失败/.test(
        (await page.locator('.tc-plan-card .tc-pc-detail').textContent()) || ''))
      const detailXiafa = await page.locator('.tc-pc-detail-head button', { hasText: '下发' }).count()
      check('展开明细后出现「下发」按钮（点击明细才展示）', detailXiafa === 1)
    } else {
      // 有缓存：必须即时展示明细（<3s 内出现列表），不允许再进「加载中…」甚至卡死
      check(`第 ${i} 次展开：缓存即时展示无卡顿（${ms}ms，${lines} 行）`, expectLines ? (lines > 0 && ms < 3000) : ms < 3000)
    }

    await head.click()
    await page.waitForFunction(() => !document.querySelector('.tc-plan-card .tc-pc-detail'), null, { timeout: 5000 })
    check(`第 ${i} 次收起：明细面板关闭`, true)
  }

  await page.screenshot({ path: 'tests/_artifacts/tc_draft_expand_fixed.png', fullPage: false })

  const fatal = fatalErrors.filter((m) => !/Failed to load resource|ERR_/i.test(m))
  check('页面无 JS 致命错误', fatal.length === 0, fatal.slice(0, 2).join(' | '))
} catch (e) {
  console.log('\n[EXCEPTION]', e.message)
  FAIL.push('异常中断：' + e.message)
} finally {
  await browser.close()
}
console.log(`\n${FAIL.length ? '❌ 未通过' : '✅ 全部通过'}  PASS=${PASS.length} FAIL=${FAIL.length}`)
process.exit(FAIL.length ? 1 : 0)

// tests/verify_qq_bridge_ui_v2.mjs
// ============================================================================
// 2026-09-06 UI 重构验收（左侧分组导航 + 右侧行型表单 + 状态 dashboard + 搜索 + 折叠）
//   - .qq-panel 填满 .main
//   - 左侧 .qq-nav 分组导航存在，按钮数 == 分组数
//   - 右侧 .qq-dash 状态卡 4 张
//   - 行型配置项：说明(.qq-row-info)在左、控件(.qq-ctrl)在右，且同行
//   - 核心红色层级：nav core 项 / group core 卡片 / row core 行
//   - 搜索过滤：输入无匹配词 -> .qq-empty 出现；清空 -> 分组恢复
//   - 分组折叠：点击 header -> .qq-items 收起
//   - footer 落在 .qq-panel 内且可见
// 机器判定：所有断言 assert + 非零退出，由系统判通过/失败。
// ============================================================================
import { chromium } from 'playwright'
import fs from 'fs'
import path from 'path'

const BASE = 'http://127.0.0.1:8099'
const OUT_DIR = 'D:/AI/manju_agent/tests/_artifacts'
fs.mkdirSync(OUT_DIR, { recursive: true })

const results = []
function assert(cond, msg) {
  const pass = !!cond
  results.push({ pass, msg })
  console.log((pass ? '  PASS ' : '  FAIL ') + msg)
  if (!pass) process.exitCode = 1
}

const browser = await chromium.launch({ headless: true })
const ctx = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  ignoreHTTPSErrors: true,
})
const page = await ctx.newPage()
await page.route('**/*', (route) => {
  const h = { ...route.request().headers(), 'cache-control': 'no-cache', pragma: 'no-cache' }
  route.continue({ headers: h })
})

await page.goto(BASE + '/qq-bridge', { waitUntil: 'networkidle', timeout: 30000 })
await page.waitForSelector('.qq-panel', { timeout: 15000 })
await page.waitForTimeout(1200)

// 默认 tab 是「对话」（2026-09-07 新增），本测试验证配置页结构，
// 需先切到「机器人配置」tab 才渲染 .qq-nav / .qq-group / .qq-row 等元素。
await page.locator('.qq-tabs button', { hasText: '机器人配置' }).click()
await page.waitForSelector('.qq-nav', { timeout: 10000 })
await page.waitForTimeout(800)

const shot = path.join(OUT_DIR, 'qq-ui-v2-1440x900.png')
await page.screenshot({ path: shot, fullPage: false })
console.log('  screenshot: ' + shot)

// ---- 基本结构 ----
const mainW = await page.evaluate(() => Math.round(document.querySelector('.main').getBoundingClientRect().width))
const panelW = await page.evaluate(() => Math.round(document.querySelector('.qq-panel').getBoundingClientRect().width))
assert(panelW / mainW > 0.98, `panel fills main (${(panelW / mainW * 100).toFixed(1)}%)`)

const navVisible = await page.locator('.qq-nav').isVisible()
assert(navVisible, 'left group nav visible (wide screen)')
const navCount = await page.locator('.qq-nav-item').count()
const groupCount = await page.locator('.qq-group').count()
assert(navCount === groupCount && navCount > 0, `nav buttons == groups (${navCount} == ${groupCount})`)

const dashCount = await page.locator('.qq-dash .dash-card').count()
assert(dashCount === 4, `status dashboard has 4 cards (${dashCount})`)

// ---- 行型布局：说明在左、控件在右，同行 ----
const rowGeom = await page.evaluate(() => {
  const row = document.querySelector('.qq-row')
  const info = row.querySelector('.qq-row-info')
  const ctrl = row.querySelector('.qq-ctrl')
  const ir = info.getBoundingClientRect()
  const cr = ctrl.getBoundingClientRect()
  return {
    infoRight: Math.round(ir.right),
    ctrlLeft: Math.round(cr.left),
    infoTop: Math.round(ir.top),
    ctrlTop: Math.round(cr.top),
  }
})
console.log(`  row infoRight=${rowGeom.infoRight} ctrlLeft=${rowGeom.ctrlLeft} infoTop=${rowGeom.infoTop} ctrlTop=${rowGeom.ctrlTop}`)
assert(rowGeom.infoRight <= rowGeom.ctrlLeft, `row: info(left) before ctrl(right)`)
assert(Math.abs(rowGeom.infoTop - rowGeom.ctrlTop) < 30, `row: info & ctrl on same line`)

const firstGroupRows = await page.locator('.qq-group').first().locator('.qq-row').count()
assert(firstGroupRows >= 3, `first group has >=3 rows (${firstGroupRows})`)

// ---- 核心红色层级 ----
const coreNav = await page.locator('.qq-nav-item.core').count()
const coreGroup = await page.locator('.qq-group.core').count()
const coreRow = await page.locator('.qq-row.core').count()
assert(coreNav >= 1 && coreGroup >= 1, `core hierarchy: nav core=${coreNav} group core=${coreGroup}`)
console.log(`  core: nav=${coreNav} group=${coreGroup} row=${coreRow}`)

// ---- 搜索过滤 ----
const totalBefore = await page.locator('.qq-group').count()
await page.fill('.qq-search-input', 'zzz_nomatch_xyz')
await page.waitForTimeout(400)
const emptyVisible = await page.locator('.qq-empty').isVisible()
assert(emptyVisible, 'search no-match -> .qq-empty shown')
await page.fill('.qq-search-input', '')
await page.waitForTimeout(400)
const totalAfter = await page.locator('.qq-group').count()
assert(totalAfter === totalBefore, `search cleared -> groups restored (${totalAfter} == ${totalBefore})`)

// 搜索一个真实关键词（核心标识如 "QQ" 或 "身份"），确认能命中
await page.fill('.qq-search-input', 'QQ')
await page.waitForTimeout(400)
const matchedGroups = await page.locator('.qq-group').count()
const matchedRows = await page.locator('.qq-row').count()
console.log(`  search "QQ": groups=${matchedGroups} rows=${matchedRows}`)
assert(matchedRows > 0, 'search real keyword hits rows')

// ---- 分组折叠 ----
await page.fill('.qq-search-input', '')
await page.waitForTimeout(300)
const firstHead = page.locator('.qq-group-head').first()
const itemsH_before = await page.evaluate(() => {
  const el = document.querySelector('.qq-group .qq-items')
  return el ? el.getBoundingClientRect().height : -1
})
await firstHead.click()
await page.waitForTimeout(400)
const itemsCollapsed = await page.evaluate(() => {
  const el = document.querySelector('.qq-group .qq-items')
  if (!el) return true
  const st = getComputedStyle(el)
  return st.display === 'none' || el.getBoundingClientRect().height < 2
})
console.log(`  group items height before=${itemsH_before} collapsed=${itemsCollapsed}`)
assert(itemsH_before > 0 && itemsCollapsed, 'click group header collapses its items')

// ---- footer 在 panel 内 ----
const footerInPanel = await page.locator('.qq-panel .qq-foot-note').count()
assert(footerInPanel === 1, 'footer lives inside .qq-panel')
const footerVisible = await page.locator('.qq-foot-note').isVisible()
assert(footerVisible, 'footer note visible')

await browser.close()

const passed = results.filter((r) => r.pass).length
const failed = results.filter((r) => !r.pass).length
console.log(`\n=== RESULT ===\npass ${passed}/${results.length}  fail ${failed}`)
if (failed > 0) {
  console.log('FAILED:')
  results.filter((r) => !r.pass).forEach((r) => console.log('  - ' + r.msg))
  process.exit(1)
}
process.exit(0)

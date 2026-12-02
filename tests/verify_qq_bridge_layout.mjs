// tests/verify_qq_bridge_layout.mjs
// ============================================================================
// 2026-09-05 layout optimization verification:
//   - .qq-panel removes max-width (fills .main)
//   - items use multi-column grid (auto-fit minmax(260px,1fr))
//   - label-above-input layout
//   - textarea spans full row; secret does NOT span full row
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
}

// expectCols: groups 期望栏数（宽屏两栏；<1320px 回退单栏）
const VIEWPORTS = [
  { name: '1440x900', w: 1440, h: 900, expectCols: 2 },
  { name: '1280x800', w: 1280, h: 800, expectCols: 1 },
]

const browser = await chromium.launch({ headless: true })

async function measure(page) {
  // Single evaluate to collect all geometry reliably (avoids boundingBox NaN in clipped regions)
  return await page.evaluate(() => {
    const round = (n) => Math.round(n)
    const main = document.querySelector('.main')
    const panel = document.querySelector('.qq-panel')
    const scroll = document.querySelector('.qq-scroll')
    const groups = document.querySelector('.qq-groups')
    const mainR = main.getBoundingClientRect()
    const panelR = panel.getBoundingClientRect()

    // two-column arrangement: group rects -> distinct left positions (columns)
    const groupEls = [...groups.querySelectorAll('.qq-group')]
    const groupCols = [...new Set(groupEls.map((el) => Math.round(el.getBoundingClientRect().left)))]
    const groupWidths = [...new Set(groupEls.map((el) => Math.round(el.getBoundingClientRect().width)))]
    const footerInGroups = groups.querySelectorAll('.qq-foot-note').length
    const footerInPanel = panel.querySelectorAll('.qq-foot-note').length
    const footNoteEl = panel.querySelector('.qq-foot-note')
    const footR = footNoteEl ? footNoteEl.getBoundingClientRect() : null

    const firstGroup = document.querySelector('.qq-group')
    const items = [...firstGroup.querySelectorAll('.qq-item')]
    const itemRects = items.map((el) => {
      const r = el.getBoundingClientRect()
      return {
        top: round(r.top),
        left: round(r.left),
        width: round(r.width),
        full: el.classList.contains('full'),
        core: el.classList.contains('core'),
      }
    })

    // label above ctrl on first item
    const firstItem = items[0]
    const label = firstItem.querySelector('.qq-label')
    const ctrl = firstItem.querySelector('.qq-ctrl')
    const labelTop = round(label.getBoundingClientRect().top)
    const ctrlTop = round(ctrl.getBoundingClientRect().top)

    // every .qq-item.full -> count items in same row within its group (should be 1)
    const fullEls = [...document.querySelectorAll('.qq-item.full')]
    const fullRows = fullEls.map((el) => {
      const g = el.closest('.qq-group')
      const top = round(el.getBoundingClientRect().top)
      return [...g.querySelectorAll('.qq-item')].filter(
        (x) => Math.abs(round(x.getBoundingClientRect().top) - top) < 4,
      ).length
    })
    const fullLabels = fullEls.map((el) => {
      const l = el.querySelector('.qq-label')
      return l ? l.textContent.trim() : '(none)'
    })

    // secret items: their ancestor .qq-item must NOT be full
    const secretEls = [...document.querySelectorAll('.qq-secret')]
    const secretInfo = secretEls.map((s) => {
      const item = s.closest('.qq-item')
      const l = item ? item.querySelector('.qq-label') : null
      return {
        label: l ? l.textContent.trim() : '(none)',
        full: item ? item.classList.contains('full') : null,
      }
    })

    return {
      mainW: round(mainR.width),
      panelW: round(panelR.width),
      groupCols: groupCols.sort((a, b) => a - b),
      groupWidths,
      groupCount: groupEls.length,
      footerInGroups,
      footerInPanel,
      footerBottom: footR ? round(footR.bottom) : null,
      scrollH: scroll ? scroll.scrollHeight : null,
      scrollClientH: scroll ? scroll.clientHeight : null,
      groupsScrollH: groups.scrollHeight,
      groupsClientH: groups.clientHeight,
      itemRects,
      labelTop,
      ctrlTop,
      fullCount: fullEls.length,
      fullRows,
      fullLabels,
      secretInfo,
    }
  })
}

for (const vp of VIEWPORTS) {
  console.log(`\n[${vp.name}]`)
  const ctx = await browser.newContext({
    viewport: { width: vp.w, height: vp.h },
    ignoreHTTPSErrors: true,
    extraHTTPHeaders: { 'cache-control': 'no-cache' },
  })
  const page = await ctx.newPage()
  // force no-cache on every request to avoid stale JS chunk
  await page.route('**/*', (route) => {
    const h = { ...route.request().headers(), 'cache-control': 'no-cache', pragma: 'no-cache' }
    route.continue({ headers: h })
  })

  await page.goto(BASE + '/qq-bridge', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.qq-panel', { timeout: 15000 })
  await page.waitForTimeout(1200)

  const shot = path.join(OUT_DIR, `qq-layout-${vp.name}.png`)
  await page.screenshot({ path: shot, fullPage: false })
  console.log('  screenshot: ' + shot)

  const d = await measure(page)

  console.log(`  panelW=${d.panelW} mainW=${d.mainW}`)
  assert(d.panelW / d.mainW > 0.98, `panel fills main (${(d.panelW / d.mainW * 100).toFixed(1)}%)`)

  // two-column arrangement of groups
  console.log(`  groups=${d.groupCount} colLefts=${JSON.stringify(d.groupCols)} widths=${JSON.stringify(d.groupWidths)}`)
  assert(
    d.groupCols.length === vp.expectCols,
    `groups arranged in ${vp.expectCols} column(s) (actual ${d.groupCols.length})`,
  )
  const maxGroupW = Math.max(...d.groupWidths)
  console.log(`  maxGroupW=${maxGroupW}`)
  if (vp.expectCols === 2) {
    // 两栏模式：单栏宽度应适中（不再横向铺满导致输入框过长）
    assert(maxGroupW <= 700, `group width not over-stretched (${maxGroupW}px <= 700)`)
  }
  // 无论单/两栏：单个 item（输入框）宽度都应在舒适区间，不被拉得过长
  const maxItemW = Math.max(...d.itemRects.map((r) => r.width))
  console.log(`  maxItemW=${maxItemW}`)
  assert(maxItemW <= 430, `input box width stays comfortable (${maxItemW}px <= 430)`)

  const itemCount = d.itemRects.length
  console.log(`  first group items: ${itemCount}`)
  assert(itemCount >= 5, `first group has >=5 items (${itemCount})`)

  // multi-column: group item rects by row (top), max columns per row >= 2
  const rows = []
  for (const b of d.itemRects) {
    const r = rows.find((x) => Math.abs(x.top - b.top) < 4)
    if (r) r.items.push(b)
    else rows.push({ top: b.top, items: [b] })
  }
  const maxCols = Math.max(...rows.map((r) => r.items.length))
  console.log(`  rows=${rows.length} maxColsInRow=${maxCols}`)
  assert(maxCols >= 2, `items multi-column layout (max ${maxCols} cols/row)`)

  // label above input
  console.log(`  labelTop=${d.labelTop} ctrlTop=${d.ctrlTop}`)
  assert(d.labelTop < d.ctrlTop, `label above ctrl (label ${d.labelTop} < ctrl ${d.ctrlTop})`)

  // core red hierarchy present in first group
  const coreCount = d.itemRects.filter((b) => b.core).length
  console.log(`  core items: ${coreCount}`)
  assert(coreCount >= 1, `core items red hierarchy (${coreCount})`)

  // textarea spans full row
  console.log(`  full items: ${d.fullCount} labels=${JSON.stringify(d.fullLabels)}`)
  assert(d.fullCount >= 1, `textarea spans full row (${d.fullCount})`)
  const fullOk = d.fullRows.every((n) => n === 1)
  console.log(`  full row item counts: ${JSON.stringify(d.fullRows)}`)
  assert(fullOk, `each full item occupies its row alone`)

  // secret does NOT span full row
  console.log(`  secret items: ${JSON.stringify(d.secretInfo)}`)
  const secretOk = d.secretInfo.every((s) => s.full === false)
  assert(secretOk, `secret items do NOT span full row (narrow col)`)

  // footer: must live in .qq-panel (fixed bottom), NOT in .qq-groups (was a column item -> floats)
  console.log(`  footerInGroups=${d.footerInGroups} footerInPanel=${d.footerInPanel}`)
  assert(d.footerInGroups === 0, 'footer removed from .qq-groups (not floating as column item)')
  assert(d.footerInPanel === 1, 'footer lives inside .qq-panel (pinned to bottom)')
  const footVisible = await page.locator('.qq-foot-note').isVisible()
  assert(footVisible, 'footer note visible')

  // multi-column reduces scroll overflow (measured on .qq-scroll wrapper)
  const overflow = (d.scrollH ?? d.groupsScrollH) - (d.scrollClientH ?? d.groupsClientH)
  console.log(`  scroll wrapper scrollH=${d.scrollH} clientH=${d.scrollClientH} overflow=${overflow}`)
  assert(overflow < 2500, `scroll overflow reduced by multi-column (${overflow}px)`)

  await ctx.close()
}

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

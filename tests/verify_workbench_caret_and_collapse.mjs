// tests/verify_workbench_caret_and_collapse.mjs
// 验证 Workbench 创意工坊 4 处展开按钮 (tg-caret / th-caret / nd-caret / out-toggle) 放大到 ≥22x22 + 触摸高亮
// 验证成品区 wb-output 默认折叠到底部一行（高度 ≤ 60px），点击 out-toggle 后展开（高度 > 200px），
// 思考流 think-list 仍可滚动（不受成品区折叠影响）
import { chromium } from 'playwright'

const OK = 'WB_CARET_AND_COLLAPSE_OK'
const TARGET_TITLE = '赛马娘同人'  // _work_snapshot.db 3 轮 25 recs + 剧本卡 output

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPSErrors: true })
const page = await ctx.newPage()
const errs = []
page.on('pageerror', (e) => errs.push('pageerror: ' + e.message))
page.on('console', (m) => { if (m.type() === 'error') errs.push('console.error: ' + m.text()) })

await page.goto('http://127.0.0.1:8099/creative', { waitUntil: 'domcontentloaded' })
await page.waitForSelector('.think-list', { timeout: 15000 })

// 开会话库 → 选赛马娘同人
await page.locator('button:has-text("会话库")').first().click()
await page.locator(`text=${TARGET_TITLE}`).first().click()

// 等成品区 + 思考流多轮渲染
await page.waitForSelector('.wb-output', { timeout: 15000 })
await page.waitForFunction(
  () => document.querySelectorAll('.th-caret').length >= 2 && document.querySelector('.nd-caret'),
  { timeout: 15000 }
)

await page.screenshot({ path: 'd:/AI/manju_agent/_verify_out/workbench_caret_collapsed.png', fullPage: false })

// 断言 1：4 类 caret 尺寸 ≥ 22x22 + 圆角 + 触摸高亮（transition 含 bg/color/transform）
const sizes = await page.evaluate(() => {
  const out = {}
  for (const sel of ['.tg-caret', '.th-caret', '.nd-caret', '.out-toggle']) {
    const el = document.querySelector(sel)
    if (!el) { out[sel] = null; continue }
    const r = el.getBoundingClientRect()
    const cs = getComputedStyle(el)
    out[sel] = { w: Math.round(r.width), h: Math.round(r.height), br: cs.borderRadius, fs: cs.fontSize, transition: cs.transition }
  }
  return out
})
console.log('4 类按钮尺寸:', JSON.stringify(sizes, null, 2))
for (const [sel, sz] of Object.entries(sizes)) {
  if (!sz) { console.error(`FAIL: ${sel} 未渲染`); process.exit(1) }
  if (sz.w < 22 || sz.h < 22) { console.error(`FAIL: ${sel} 尺寸 ${sz.w}x${sz.h} < 22x22（未放大）`); process.exit(1) }
  if (!sz.transition.includes('background') && !sz.transition.includes('background-color')) {
    console.error(`FAIL: ${sel} transition 缺背景色过渡 (${sz.transition})`); process.exit(1)
  }
}

// 断言 2：真实 hover 后背景色变化（caret 高亮）
const caret = page.locator('.th-caret').first()
const bgBefore = await caret.evaluate((e) => getComputedStyle(e).backgroundColor)
await caret.hover()
await page.waitForTimeout(120)
const bgAfter = await caret.evaluate((e) => getComputedStyle(e).backgroundColor)
console.log('th-caret hover bg:', bgBefore, '→', bgAfter)
if (bgBefore === bgAfter) { console.error('FAIL: th-caret hover 背景色未变化（无触摸高亮）'); process.exit(1) }

// 断言 3：wb-output 默认折叠到一行（紧贴 wb-refine 顶）
const collapsedDefault = await page.evaluate(() => {
  const out = document.querySelector('.wb-output')
  if (!out) return null
  const body = out.querySelector('.out-body')
  const refine = document.querySelector('.wb-refine')
  // 折叠态下两 section 之间的视觉间隙（应 ≤ 0，因 margin-bottom:-1px 合并 border）
  let gap = null
  if (out && refine) {
    const oR = out.getBoundingClientRect()
    const rR = refine.getBoundingClientRect()
    gap = rR.top - oR.bottom
  }
  return {
    hasClass: out.classList.contains('collapsed'),
    height: Math.round(out.getBoundingClientRect().height),
    bodyDisplay: body ? getComputedStyle(body).display : null,
    toggleText: out.querySelector('.out-toggle')?.textContent?.trim(),
    gapToRefine: gap,
    // 视觉上"附着"：折叠态的顶/左/右 border 应该跟 wb-refine 一致
    borderTopColor: getComputedStyle(out).borderTopColor,
    borderTopWidth: getComputedStyle(out).borderTopWidth,
    borderBottomWidth: getComputedStyle(out).borderBottomWidth,
  }
})
console.log('wb-output 默认状态:', collapsedDefault)
if (!collapsedDefault) { console.error('FAIL: wb-output 不存在'); process.exit(1) }
if (!collapsedDefault.hasClass) { console.error('FAIL: 默认应 .collapsed=true'); process.exit(1) }
if (collapsedDefault.height > 35) { console.error(`FAIL: 默认高度 ${collapsedDefault.height}px > 35px（应紧贴 wb-refine 的 28px 薄 bar）`); process.exit(1) }
if (collapsedDefault.bodyDisplay !== 'none') { console.error('FAIL: out-body 应 display:none, 实际 ${collapsedDefault.bodyDisplay}'); process.exit(1) }
if (collapsedDefault.gapToRefine > 1) { console.error(`FAIL: 折叠态跟 wb-refine 间隙 ${collapsedDefault.gapToRefine}px > 1px（应紧贴=0）`); process.exit(1) }
if (collapsedDefault.borderBottomWidth !== '0px') { console.error(`FAIL: 折叠态 border-bottom 应 0, 实际 ${collapsedDefault.borderBottomWidth}`); process.exit(1) }
// ★ 新铁律：按钮文字只能是单 chevron 字符（▾ 或 ▴），不能含"展开"/"折叠"/"剧"等中文
if (!collapsedDefault.toggleText || collapsedDefault.toggleText.length > 1) { console.error(`FAIL: toggle 按钮文字应是单字符 chevron, 实际 ${JSON.stringify(collapsedDefault.toggleText)}`); process.exit(1) }
if (!['▾', '▴'].includes(collapsedDefault.toggleText)) { console.error(`FAIL: 折叠态 toggle 应为 ▾ 或 ▴, 实际 ${JSON.stringify(collapsedDefault.toggleText)}`); process.exit(1) }
// 折叠态方向必须是 ▾（向下展开）
if (collapsedDefault.toggleText !== '▾') { console.error(`FAIL: 折叠态 toggle 应为 ▾（提示向下展开）, 实际 ${collapsedDefault.toggleText}`); process.exit(1) }

// 断言 4：思考流 think-list 仍可滚动（max-height=60vh + scrollHeight>clientHeight）
const thinkListOk = await page.evaluate(() => {
  const list = document.querySelector('.think-list')
  if (!list) return null
  return {
    maxHeight: getComputedStyle(list).maxHeight,
    scrollHeight: list.scrollHeight,
    clientHeight: list.clientHeight,
    scrollable: list.scrollHeight > list.clientHeight,
  }
})
console.log('think-list:', thinkListOk)
if (!thinkListOk) { console.error('FAIL: think-list 缺失'); process.exit(1) }
if (!thinkListOk.scrollable) { console.error('FAIL: think-list 内容太少不可滚'); process.exit(1) }
if (!thinkListOk.maxHeight.includes('vh') && !thinkListOk.maxHeight.includes('px')) { console.error('FAIL: think-list max-height 缺单位'); process.exit(1) }

// 断言 5：点击 out-toggle → 展开
await page.locator('.out-toggle').first().click()
await page.waitForTimeout(180)
const expandedAfter = await page.evaluate(() => {
  const out = document.querySelector('.wb-output')
  const body = out.querySelector('.out-body')
  return {
    hasClass: out.classList.contains('collapsed'),
    height: Math.round(out.getBoundingClientRect().height),
    bodyDisplay: getComputedStyle(body).display,
    toggleText: out.querySelector('.out-toggle')?.textContent?.trim(),
  }
})
console.log('点击 out-toggle 后:', expandedAfter)
if (expandedAfter.hasClass) { console.error('FAIL: 点击后仍 .collapsed'); process.exit(1) }
if (expandedAfter.height < 200) { console.error(`FAIL: 展开后高度 ${expandedAfter.height}px < 200px（应显示完整剧本卡）`); process.exit(1) }
if (expandedAfter.bodyDisplay === 'none') { console.error('FAIL: out-body 仍 display:none'); process.exit(1) }
// 展开态按钮文字必须是 ▴（向上折叠），单字符
if (expandedAfter.toggleText !== '▴') { console.error(`FAIL: 展开态 toggle 应为 ▴, 实际 ${JSON.stringify(expandedAfter.toggleText)}`); process.exit(1) }

await page.screenshot({ path: 'd:/AI/manju_agent/_verify_out/workbench_caret_expanded.png', fullPage: false })

// 断言 6：再点 → 折叠回一行
await page.locator('.out-toggle').first().click()
await page.waitForTimeout(180)
const collapsedAgain = await page.evaluate(() => {
  const out = document.querySelector('.wb-output')
  return { hasClass: out.classList.contains('collapsed'), height: Math.round(out.getBoundingClientRect().height) }
})
console.log('再点后:', collapsedAgain)
if (!collapsedAgain.hasClass) { console.error('FAIL: 再点后未折叠'); process.exit(1) }
if (collapsedAgain.height > 35) { console.error(`FAIL: 再点后高度 ${collapsedAgain.height}px > 35px`); process.exit(1) }

if (errs.length) console.warn('JS errors (不致命):', errs.slice(0, 5))
console.log(OK)
await browser.close()

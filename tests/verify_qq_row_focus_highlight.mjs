// tests/verify_qq_row_focus_highlight.mjs
// ============================================================================
// 2026-09-07 编辑中高亮验收：参数页面任意 row 进入编辑状态（focus 或 click）
// 时，该行 .qq-row 必须有可见的高亮边框（vivid purple），指示用户"当前正在
// 编辑的是这一行"；离开 focus 后高亮消失。
//
// 实现（已落地 src/components/QQBridgePanel.vue）：
//   .qq-row:focus-within {
//     background: rgba(138, 92, 255, .08);
//     box-shadow: 0 0 0 1.5px rgba(138, 92, 255, .55);
//   }
//   .qq-row:focus-within::before { /* 左侧 3px 紫蓝条 */ }
//
// 验收范围：
//   1) 切到「机器人配置」tab，等待 schema 加载
//   2) 找到 LOCAL_NEGATIVE_PROMPT 这一行（textarea 在 .qq-row.full 块内）
//   3) 默认状态下 .qq-row 处于 normal（无 focus-within 时 box-shadow=normal none）
//   4) .click() 让 textarea 获得 focus（或直接 .focus()），断言 :focus-within 命中
//      → .qq-row 的 computed box-shadow 应非 "none"
//      → 应出现 before 伪元素（紫蓝渐变条）
//   5) 点其它行（LOCAL_STRENGTH — 数字 input）：前一行高亮消失，新行高亮出现
//   6) 截屏存证
//
// 机器判定：所有断言 assert + 非零退出码，由系统判通过/失败。
//
// 前置：8099 前端已 build 且 8099/8080 都在跑
//   npm run build（QQBridgePanel.vue 改动必须 build 才能在 dist 生效）
// 浏览器缓存已加 ignoreHTTPCache 防旧 bundle 干扰
// ============================================================================
import { chromium } from 'playwright'
import fs from 'fs'
import path from 'path'

const BASE = 'http://127.0.0.1:8099'
const OUT_DIR = 'D:/AI/manju_agent/tests/_artifacts'
fs.mkdirSync(OUT_DIR, { recursive: true })

const FAIL = []
function assert(cond, msg) {
  const ok = !!cond
  console.log((ok ? '  PASS ' : '  FAIL ') + msg)
  if (!ok) FAIL.push(msg)
}

const browser = await chromium.launch({ headless: true })
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
const page = await ctx.newPage()

const pageErrors = []
page.on('pageerror', (e) => pageErrors.push(e.message))
page.on('console', (m) => {
  if (m.type() === 'error') pageErrors.push('console.error: ' + m.text())
})

// 强制不缓存，防止读到上次 build 的旧 bundle
await page.route('**/*', (route) => {
  const h = { ...route.request().headers(), 'cache-control': 'no-cache', pragma: 'no-cache' }
  route.continue({ headers: h })
})

await page.goto(BASE + '/qq-bridge', { waitUntil: 'networkidle', timeout: 30000 })
await page.waitForSelector('.qq-panel', { timeout: 15000 })

// 切到「机器人配置」tab
const configTab = page.locator('.qq-tabs button:has-text("机器人配置"), .qq-tabs span:has-text("机器人配置"), .qq-tabs *:has-text("机器人配置")').first()
await configTab.click()
await page.waitForTimeout(800)

// 等待 config schema 加载到 .qq-row 行
await page.waitForSelector('.qq-row .qq-label', { timeout: 15000 })

// 找 LOCAL_NEGATIVE_PROMPT 的 textarea（textarea 必在 .qq-row.full 内）
const negRow = page.locator('.qq-row', { has: page.locator('label:has-text("本地负面词")') })
const negTextarea = negRow.locator('textarea.qq-input')
const negCount = await negRow.count()
const taCount = await negTextarea.count()
assert(negCount >= 1, `找到本地负面词行 (.qq-row) ≥1，实际 ${negCount}`)
assert(taCount >= 1, `本地负面词行含 textarea，实际 ${taCount}（若 0 请确认 schema 与否已加载）`)

if (negCount < 1 || taCount < 1) {
  await page.screenshot({ path: path.join(OUT_DIR, 'qq-row-focus-fail-no-textarea.png') })
  await browser.close()
  console.log('\nFAIL: 未找到目标行，提前退出')
  process.exitCode = 1
  process.exit(1)
}

// ---- 1) 默认状态：没有 focus，box-shadow 应该是 'none' 或极弱 ----
const initialShadow = await negRow.evaluate((el) => getComputedStyle(el).boxShadow)
const initialBg = await negRow.evaluate((el) => getComputedStyle(el).backgroundColor)
console.log('  [默认] box-shadow:', initialShadow, '| bg:', initialBg)
// 默认无 focus 时不应有紫色光晕（允许 rgba 透明）
assert(/(none|rgba\(0,\s*0,\s*0,\s*0\))/.test(initialShadow) ||
  !initialShadow.includes('rgba(138'),
  `默认无 focus 时不应有紫色 (rgba(138, 92, 255, …)) 阴影，实际 ${initialShadow}`)

// ---- 2) 聚焦 textarea：高亮出现 ----
await negTextarea.focus()
await page.waitForTimeout(220)

const focusedShadow = await negRow.evaluate((el) => getComputedStyle(el).boxShadow)
const focusedBg = await negRow.evaluate((el) => getComputedStyle(el).backgroundColor)
const beforeContent = await negRow.evaluate((el) => {
  const before = window.getComputedStyle(el, '::before')
  return { content: before.content, width: before.width, bg: before.backgroundImage }
})
console.log('  [聚焦] box-shadow:', focusedShadow)
console.log('  [聚焦] background:', focusedBg)
console.log('  [聚焦] ::before:', JSON.stringify(beforeContent))

assert(!/(none)/.test(focusedShadow),
  `focus 后 box-shadow 不应是 none，实际 ${focusedShadow}`)
assert(/rgba\(138,\s*92,\s*255/.test(focusedShadow) ||
  /rgba\(255,\s*77,\s*141/.test(focusedShadow),
  `focus 后 box-shadow 应含紫色或红色高亮，实际 ${focusedShadow}`)
// CSS getComputedStyle 返回 ::before content：
//   "none" / "normal" = 没有 content（未触发 :focus-within 时就是 none）
//   '""' （含字符串 "")  = CSS 里写了 content: '' 但带引号空串
//   'linear-gradient(...)' 或 unicode 字符 = CSS 里写了非空 content
// 我们的 ::before 用了 content: ''，所以 focus 后应是 '""'；blur 后是 'none'
const contentStr = String(beforeContent.content)
const contentOK = contentStr === '""' || (contentStr !== 'none' && contentStr !== 'normal' && contentStr !== '')
assert(contentOK,
  `focus 后 ::before 应有 content（CSS 里写了 content: "" 应见 '""'），实际=${JSON.stringify(beforeContent.content)}（"none"/"normal"/empty 即未触发 :focus-within）`)

assert(/linear-gradient/.test(beforeContent.bg || ''),
  `focus 后 ::before 背景应是 linear-gradient 紫蓝渐变，实际 ${beforeContent.bg}`)
assert(beforeContent.width !== '0px',
  `focus 后 ::before 宽度应非 0，实际 ${beforeContent.width}`)

await page.screenshot({
  path: path.join(OUT_DIR, 'qq-row-focus-active.png'),
  clip: await negRow.boundingBox().then((b) => ({
    x: Math.max(b.x - 30, 0),
    y: Math.max(b.y - 30, 0),
    width: Math.min(b.width + 60, 1440),
    height: b.height + 60,
  })).catch(() => null),
})

// ---- 3) 切焦点到另一行：原行高亮消失，新行高亮出现 ----
const strengthRow = page.locator('.qq-row', { has: page.locator('label:has-text("本地重绘幅度")') })
const strengthInput = strengthRow.locator('input.qq-input')
const strengthRowCount = await strengthRow.count()
const strengthInCount = await strengthInput.count()
assert(strengthRowCount >= 1, `找到「本地重绘幅度」行 ≥1，实际 ${strengthRowCount}`)
assert(strengthInCount >= 1, `找到「本地重绘幅度」input ≥1，实际 ${strengthInCount}`)

if (strengthInCount >= 1) {
  await strengthInput.focus()
  await page.waitForTimeout(220)

  const negShadowAfter = await negRow.evaluate((el) => getComputedStyle(el).boxShadow)
  const strengthShadow = await strengthRow.evaluate((el) => getComputedStyle(el).boxShadow)
  console.log('  [切焦点] 原行 box-shadow:', negShadowAfter)
  console.log('  [切焦点] 新行 box-shadow:', strengthShadow)

  assert(/(none)/.test(negShadowAfter) || !negShadowAfter.includes('rgba(138'),
    `焦点切走后原行不应再有紫色高亮，实际 ${negShadowAfter}`)
  assert(!/(none)/.test(strengthShadow) && /(rgba\(138|rgba\(255)/.test(strengthShadow),
    `焦点切走后新行应有紫色或红色高亮，实际 ${strengthShadow}`)
}

// ---- 4) 任意修改下，确认 focus 在数值输入上也能命中（不只是 textarea） ----
// 已由 step 3 覆盖；额外验证 blur 后高亮消失
await page.evaluate(() => document.activeElement.blur())
await page.waitForTimeout(200)
const blurredShadow = await negRow.evaluate((el) => getComputedStyle(el).boxShadow)
const blurredShadowOnStrength = await strengthRow.evaluate((el) => getComputedStyle(el).boxShadow)
assert(/(none)/.test(blurredShadow) || !blurredShadow.includes('rgba(138'),
  `blur 后原行应无高亮，实际 ${blurredShadow}`)
assert(/(none)/.test(blurredShadowOnStrength) || !blurredShadowOnStrength.includes('rgba(138'),
  `blur 后新行应无高亮，实际 ${blurredShadowOnStrength}`)

// ---- 5) 页面 JS 错误过滤（不影响主功能） ----
const fatal = pageErrors.filter((m) => !/Failed to load resource/i.test(m))
assert(fatal.length === 0, `页面无 JS 致命错误，实际：${JSON.stringify(fatal).slice(0, 200)}`)

await browser.close()

console.log('\n========================================')
if (FAIL.length === 0) {
  console.log('QQ_ROW_FOCUS_HIGHLIGHT_OK  所有断言通过')
  process.exit(0)
} else {
  console.log(`QQ_ROW_FOCUS_HIGHLIGHT_FAIL  ${FAIL.length} 条失败：`)
  FAIL.forEach((m, i) => console.log(`  ${i + 1}. ${m}`))
  process.exit(1)
}

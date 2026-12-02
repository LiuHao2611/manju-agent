// 验证「展开思考步骤条后可正常滚动」修复（2026-09-28 用户报 bug）。
// 判定：展开后视图不再被钉回底部（能看到步骤条从头开始）+ 滚轮上/下均生效。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
function assert(cond, msg) { if (!cond) throw new Error('ASSERT FAIL: ' + msg) }
const log = (...a) => console.log(...a)

const browser = await chromium.launch()
try {
  const ctx = await browser.newContext({ ignoreHTTPCache: true, viewport: { width: 1440, height: 900 } })
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(String(e)))
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  await page.waitForTimeout(1500)

  // 找有 AI 消息的会话
  let aiMsg = await page.locator('.ai-msg').count()
  if (aiMsg === 0) {
    await page.locator('button', { hasText: '会话库' }).first().click()
    await page.waitForTimeout(500)
    const items = page.locator('.wb-lib .lib-item')
    const n = Math.min(await items.count(), 6)
    for (let i = 0; i < n; i++) {
      await items.nth(i).click()
      await page.waitForTimeout(900)
      if ((await page.locator('.ai-msg').count()) > 0) break
    }
    await page.keyboard.press('Escape').catch(() => {})
    await page.waitForTimeout(300)
  }
  assert((await page.locator('.ai-msg').count()) > 0, '没有可测的 AI 消息会话')

  const boxState = () => page.evaluate(() => {
    const b = document.querySelector('.think-list')
    return { top: Math.round(b.scrollTop), sh: b.scrollHeight, ch: b.clientHeight }
  })

  // 成品浮层默认应为折叠（修复 4）
  const outBodyVisible = await page.locator('.wb-output .out-body').isVisible().catch(() => false)
  assert(!outBodyVisible, '成品浮层默认应折叠（不再遮挡思考流）')
  log('✓ 成品浮层默认折叠')

  const before = await boxState()
  await page.locator('.ai-msg .steps-bar').first().click()
  await page.waitForTimeout(900) // 等 smooth scrollIntoView 完成
  const after = await boxState()
  const detail = page.locator('.ai-msg .steps-detail').first()
  assert(await detail.isVisible(), '展开后 .steps-detail 不可见')
  const barTop = await page.locator('.ai-msg .steps-bar').first().boundingBox()
  assert(barTop && barTop.y >= 0, `展开后步骤条仍在视口上方（y=${barTop && barTop.y}），未滚动到可读位置`)
  log(`✓ 展开后步骤条滚进视口顶部（scrollTop ${before.top} → ${after.top}）`)

  // 滚轮上 → 下 往复
  const bb = await page.locator('.think-list').boundingBox()
  const px = bb.x + bb.width / 2, py = bb.y + Math.min(bb.height / 2, 200)
  await page.mouse.move(px, py)
  await page.mouse.wheel(0, -400); await page.waitForTimeout(300)
  const up1 = await boxState()
  await page.mouse.wheel(0, -400); await page.waitForTimeout(300)
  const up2 = await boxState()
  assert(up2.top < after.top, `滚轮向上无效（${after.top} → ${up2.top}）`)
  log(`✓ 滚轮向上生效（${after.top} → ${up1.top} → ${up2.top}）`)
  await page.mouse.wheel(0, 800); await page.waitForTimeout(300)
  const down = await boxState()
  assert(down.top > up2.top, `滚轮向下无效（${up2.top} → ${down.top}）`)
  log(`✓ 滚轮向下生效（${up2.top} → ${down.top}）`)

  assert(errors.length === 0, '页面 JS 错误: ' + errors.join(' | '))
  log('✓ 无页面 JS 错误')
  await page.screenshot({ path: '_verify_out/workbench_scroll_fix.png' })
  log('ALL PASS')
  process.exit(0)
} catch (e) {
  console.error('VERIFY_FAIL:', e.message)
  process.exit(1)
} finally {
  await browser.close()
}

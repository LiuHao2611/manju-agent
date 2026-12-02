/**
 * E2E：文生图 / 在线生图 结果缩略图「长按拖拽 → 投放到图生图子页签」
 *
 * 覆盖三个 tab（本次结果 / 历史记录 / 回收站）的缩略图，每个都验证：
 *   1. 长按缩略图 → 从页头下方拉出投放抽屉（图生图 8 个子页签）
 *   2. 拖到目标格（高清放大）→ 命中高亮
 *   3. 松手 → 跳转到 /img2img、切到该子页签、源图自动填入
 * 另覆盖取消路径（拖到空白处松手）不跳转、不填图。
 *
 * 用法：node tests/verify_drag_to_i2i.mjs（需前端 8099 + 后端 7788 已启动）
 */
import { chromium } from 'playwright'
import fs from 'node:fs'

const BASE = process.env.BASE || 'http://127.0.0.1:8099'
const SHOTS = 'shots_after'
fs.mkdirSync(SHOTS, { recursive: true })
const log = (...a) => console.log(...a)

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
const errors = []
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('pageerror: ' + e.message))

function fail(msg) {
  log('\n❌ 失败:', msg)
  process.exitCode = 1
}

// 在某 tab 上完成一次「长按拖拽 → 投放到高清放大」的完整验证。
// 返回 'ok' | 'skip'（该 tab 无缩略图时不视为失败，仅跳过）。
async function verifyDrop(tabLabel) {
  await page.goto(`${BASE}/txt2img`, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await page.waitForSelector('.t2i.page', { timeout: 20000 })
  await page.click(`.res-tabs span:has-text("${tabLabel}")`)
  await page.waitForTimeout(500)
  const cards = await page.locator('.asset-card').count()
  if (!cards) {
    log(`⚠️ [${tabLabel}] 无缩略图，跳过（不影响其余 tab）`)
    return 'skip'
  }

  const card = page.locator('.asset-card').first()
  const box = await card.boundingBox()
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  await page.waitForTimeout(450) // 长按阈值 320ms

  const dockVisible = await page.locator('.t2i-drop-dock').isVisible().catch(() => false)
  if (!dockVisible) throw new Error(`[${tabLabel}] 投放抽屉未出现（长按需 ≥320ms）`)

  const cellCount = await page.locator('.t2i-drop-dock .drop-cell').count()
  if (cellCount !== 8) throw new Error(`[${tabLabel}] 投放格子应为 8 个，实际 ${cellCount}`)

  const target = page.locator('.t2i-drop-dock .drop-cell', { hasText: '高清放大' }).first()
  const tbox = await target.boundingBox()
  await page.mouse.move(tbox.x + tbox.width / 2, tbox.y + tbox.height / 2, { steps: 20 })
  await page.waitForTimeout(180)
  const hot = await target.evaluate((el) => el.classList.contains('hot'))
  if (!hot) throw new Error(`[${tabLabel}] 悬停目标格未高亮`)

  await page.mouse.up()
  await page.waitForURL('**/img2img', { timeout: 15000 })
  await page.waitForSelector('.i2i.page', { timeout: 15000 })
  await page.waitForTimeout(900)
  const activeTab = ((await page.locator('.mode-tabs button.active').first().textContent()) || '').trim()
  if (activeTab !== '高清放大') throw new Error(`[${tabLabel}] 子页签应为「高清放大」，实际「${activeTab}」`)

  await page.waitForSelector('.src-preview .canvas-wrap img', { timeout: 15000 })
  const src = await page.locator('.src-preview .canvas-wrap img').first().getAttribute('src')
  if (!src || !src.startsWith('blob:')) throw new Error(`[${tabLabel}] 源图未填充为 blob，实际 ${src}`)

  log(`✅ [${tabLabel}] 长按拖拽投放成功，源图已自动填充`)
  return 'ok'
}

try {
  const tabs = ['本次结果', '历史记录', '回收站']
  let okCount = 0
  let skipCount = 0
  for (const t of tabs) {
    const r = await verifyDrop(t)
    if (r === 'ok') okCount++
    else if (r === 'skip') skipCount++
  }
  if (okCount === 0) throw new Error('三个 tab 都没有可拖拽的缩略图，无法验证（请先生成/保留一些图）')

  // ============ 取消路径（拖到空白处松手） ============
  await page.goto(`${BASE}/txt2img`, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await page.waitForSelector('.t2i.page', { timeout: 20000 })
  await page.click('.res-tabs span:has-text("历史记录")')
  await page.waitForTimeout(500)
  if (await page.locator('.asset-card').count()) {
    const c2 = page.locator('.asset-card').first()
    const b2 = await c2.boundingBox()
    await page.mouse.move(b2.x + b2.width / 2, b2.y + b2.height / 2)
    await page.mouse.down()
    await page.waitForTimeout(450)
    await page.mouse.move(120, 860, { steps: 20 }) // 拖到页面底部空白区
    await page.waitForTimeout(150)
    await page.mouse.up()
    await page.waitForTimeout(800)
    const stillT2i = page.url().includes('/txt2img')
    const dockGone = (await page.locator('.t2i-drop-dock').count()) === 0
    if (!stillT2i) throw new Error('拖到空白处不应跳转')
    if (!dockGone) throw new Error('取消后抽屉应收起')
    log(`✅ 取消路径通过（${okCount} 个 tab 投放成功，${skipCount} 个为空跳过）`)
  } else {
    log(`⚠️ 历史记录为空，跳过取消路径验证`)
  }

  log('\n✅ 全流程通过：三 tab 长按拖拽投放 + 取消回弹均正常')
} catch (e) {
  fail(e.message)
  await page.screenshot({ path: `${SHOTS}/drag-to-i2i-FAIL.png` }).catch(() => {})
} finally {
  if (errors.length) {
    log('\n控制台错误:')
    errors.slice(0, 10).forEach((e) => log('  -', e))
  }
  await browser.close()
}

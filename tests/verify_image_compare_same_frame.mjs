// 验证「原图对比」同框对比修复（2026-09-06）：
// BUG：原图与新图分辨率/比例不同时，两张图各自渲染出不同大小的框，
//      竖线分割错位，对比失去意义（用户截图：原图小、新图大）。
// 修复：对比框由新图（in-flow）撑起，原图绝对定位 inset:0 + 100% + contain
//      铺满同一个框。断言 before/after 两个 <img> 的 bounding box 完全一致
//（用 1:1 方形原图 vs 9:16 新图这种最恶劣的比例组合验证）。
import { chromium } from 'playwright'
const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []

function assert(cond, msg) { if (!cond) throw new Error('ASSERT FAIL: ' + msg) }

// 1x1 红色 PNG（方形 1:1）——故意与新图（9:16 竖图）比例不同，验证最恶劣场景
const SQUARE_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
  'base64'
)

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, ignoreHTTPCache: true })
// 默认 mode='upscale'（DB 有 2 条 i2i_upscale，保证历史有卡可点开预览）
await ctx.addInitScript(() => { localStorage.setItem('wn_i2i_mode', JSON.stringify({ mode: 'upscale' })) })
const page = await ctx.newPage()
page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

try {
  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle' })
  await page.waitForTimeout(1500)

  // 进历史 tab
  const histTab = page.locator('button').filter({ hasText: /编辑历史|历史/ }).first()
  if (await histTab.count() > 0) await histTab.click()
  await page.waitForTimeout(800)

  // 点第一张图开预览
  const firstImg = page.locator('.gen-item img, .asset-grid .cell img').first()
  await firstImg.waitFor({ state: 'visible', timeout: 8000 })
  await firstImg.click()
  const dlg = page.locator('.el-dialog:visible').filter({ hasText: /预览|原图对比|复制全部|生成参数/ }).last()
  await dlg.waitFor({ state: 'visible', timeout: 5000 })
  await page.waitForTimeout(600)

  // 点「原图对比」。若该任务未保留源图 → 会弹文件选择，用 1:1 方形 PNG 补传
  const cmpBtn = dlg.locator('.pv-ico').filter({ hasText: /原图对比/ }).first()
  assert(await cmpBtn.count() > 0, '应有「原图对比」按钮')
  const fcPromise = page.waitForEvent('filechooser', { timeout: 4000 }).catch(() => null)
  await cmpBtn.click()
  const fc = await fcPromise
  if (fc) {
    await fc.setFiles({ name: 'square_src.png', mimeType: 'image/png', buffer: SQUARE_PNG })
  }
  // 等对比组件出现（compareMode && hasSource）
  const cmp = dlg.locator('.cmp').first()
  await cmp.waitFor({ state: 'visible', timeout: 6000 })
  await page.waitForTimeout(800) // 等图片加载稳定

  // 断言 1：before 与 after 两个 img 的 bounding box 完全一致（同框）
  const afterBox = await dlg.locator('.cmp-after').first().boundingBox()
  const beforeBox = await dlg.locator('.cmp-before').first().boundingBox()
  assert(afterBox && beforeBox, '对比组件内应同时存在原图与新图 <img>')
  const tol = 2
  assert(Math.abs(afterBox.x - beforeBox.x) <= tol, `before.x(${beforeBox.x}) 应等于 after.x(${afterBox.x})`)
  assert(Math.abs(afterBox.y - beforeBox.y) <= tol, `before.y(${beforeBox.y}) 应等于 after.y(${afterBox.y})`)
  assert(Math.abs(afterBox.width - beforeBox.width) <= tol, `before 宽(${beforeBox.width}) 应等于 after 宽(${afterBox.width}) —— 两图必须同框`)
  assert(Math.abs(afterBox.height - beforeBox.height) <= tol, `before 高(${beforeBox.height}) 应等于 after 高(${afterBox.height}) —— 两图必须同框`)

  // 断言 2：before 不应小于容器（旧 bug 场景：before 是小图浮在中间）
  const cmpBox = await cmp.boundingBox()
  assert(beforeBox.width >= cmpBox.width - tol && beforeBox.height >= cmpBox.height - tol,
    `before(${beforeBox.width}x${beforeBox.height}) 应铺满对比框(${cmpBox.width}x${cmpBox.height})`)

  // 断言 3：竖线贯穿整个对比框高度
  const divBox = await dlg.locator('.cmp-divider').first().boundingBox()
  assert(divBox, '应有对比竖线')
  assert(Math.abs(divBox.height - cmpBox.height) <= tol, `竖线高(${divBox.height})应贯穿对比框高(${cmpBox.height})`)

  // 断言 4：滑动竖线到 20% / 80%，两图 box 仍一致（对比持续有效）
  await cmp.click({ position: { x: cmpBox.width * 0.2, y: cmpBox.height * 0.5 } })
  await page.waitForTimeout(200)
  const beforeBox2 = await dlg.locator('.cmp-before').first().boundingBox()
  assert(Math.abs(beforeBox2.width - afterBox.width) <= tol && Math.abs(beforeBox2.height - afterBox.height) <= tol,
    '滑动竖线后 before/after 仍应同框')

  await page.screenshot({ path: SHOT + '/image_compare_same_frame.png', fullPage: false })
  console.log('IMAGE_COMPARE_SAME_FRAME_OK')
  console.log(`  frame=${cmpBox.width}x${cmpBox.height} before=${beforeBox.width}x${beforeBox.height} after=${afterBox.width}x${afterBox.height}`)
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await page.screenshot({ path: SHOT + '/image_compare_same_frame_fail.png' }).catch(() => {})
  await browser.close()
  process.exit(1)
}
await browser.close()
process.exit(0)

/**
 * 回归：图生图「原图对比」按钮常驻 + 无源图补传 + 缩略图固定尺寸。
 * - 任何预览弹窗，原图对比按钮都可见
 * - 无源图任务：按钮是 dashed/muted 样式，点击触发隐藏的 file input
 * - 有源图任务：按钮正常样式，可切换对比视图
 * - 缩略图（.cell）保持方形，不随原图分辨率膨胀
 */
import { chromium } from 'playwright'

const BASE = process.env.BASE || 'http://127.0.0.1:8099'
const SHOTS = 'shots_after'
const log = (...a) => console.log(...a)

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
const errors = []
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('pageerror: ' + e.message))

let failed = false
function check(c, l) { if (!c) { failed = true; log('  ✗', l) } else log('  ✓', l) }

try {
  await page.goto(`${BASE}/img2img`, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await page.waitForSelector('.i2i.page', { timeout: 20000 })
  await page.locator('.res-tabs button:has-text("编辑历史")').first().click()
  await page.waitForSelector('.asset-grid .cell', { timeout: 20000 })
  await page.waitForTimeout(500)

  // 缩略图尺寸：固定方形
  const sizes = await page.evaluate(() => {
    const cells = Array.from(document.querySelectorAll('.asset-grid .cell'))
    return cells.slice(0, 6).map((c) => {
      const r = c.getBoundingClientRect()
      return { w: Math.round(r.width), h: Math.round(r.height) }
    })
  })
  log('  缩略图尺寸:', JSON.stringify(sizes))
  check(sizes.length >= 2 && sizes.every((s) => Math.abs(s.w - s.h) < 2), '缩略图保持方形')
  const widths = sizes.map((s) => s.w)
  check(Math.max(...widths) - Math.min(...widths) < 4, '同列宽一致')

  // 遍历找：无源图单元（muted） + 有源图单元（普通）
  const totalCells = await page.locator('.asset-grid .cell').count()
  log('  历史单元总数:', totalCells)
  let idxNoSrc = -1, idxWithSrc = -1
  for (let i = 0; i < Math.min(totalCells, 8); i++) {
    // 等上一个弹窗彻底销毁（destroy-on-close 会移除 DOM），不再用 body.click 误触左上角 cell
    await page.locator('.i2i-preview-dlg').waitFor({ state: 'detached', timeout: 5000 }).catch(() => {})
    await page.waitForTimeout(200)
    await page.locator('.asset-grid .cell').nth(i).click({ force: true })
    await page.waitForSelector('.i2i-preview-dlg .pv-actions button.pv-ico', { timeout: 8000 })
    await page.waitForTimeout(400)
    // 确认弹窗对应本 cell（取 prompt 字段避免错位）
    const titlePrompt = await page.locator('.i2i-preview-dlg .pv-prompt').first().textContent().catch(() => '')
    const b = page.locator('.i2i-preview-dlg .pv-actions button.pv-ico:has-text("原图对比")').first()
    const cls = (await b.getAttribute('class')) || ''
    log(`  cell ${i}: btn.class="${cls}"  prompt="${(titlePrompt || '').slice(0, 30).trim()}"`)
    if (cls.includes('muted') && idxNoSrc < 0) idxNoSrc = i
    else if (!cls.includes('muted') && idxWithSrc < 0) idxWithSrc = i
    // 关闭当前弹窗：点击关闭按钮后严格等待 detached（含淡出过渡）再进入下一轮
    await page.locator('.i2i-preview-dlg .el-dialog__close').first().click({ force: true })
    await page.locator('.i2i-preview-dlg').waitFor({ state: 'detached', timeout: 5000 }).catch(() => {})
    if (idxNoSrc >= 0 && idxWithSrc >= 0) break
  }
  log(`  找到 idxNoSrc=${idxNoSrc}, idxWithSrc=${idxWithSrc}`)
  check(idxWithSrc >= 0, '找到有源图任务')
  check(idxNoSrc >= 0, '找到无源图任务')

  // 有源图：点击对比 → 视图渲染
  await page.locator('.asset-grid .cell').nth(idxWithSrc).click()
  await page.waitForSelector('.i2i-preview-dlg .pv-actions button.pv-ico', { timeout: 8000 })
  const b1 = page.locator('.i2i-preview-dlg .pv-actions button.pv-ico:has-text("原图对比")').first()
  check(!(await b1.getAttribute('class') || '').includes('muted'), '有源图按钮非 muted')
  await b1.click()
  await page.waitForSelector('.i2i-preview-dlg .cmp', { timeout: 8000 })
  check(true, '有源图点击对比 → ImageCompare 渲染')
  const box = await page.locator('.i2i-preview-dlg .cmp').boundingBox()
  await page.mouse.move(box.x + box.width * 0.3, box.y + box.height / 2)
  await page.waitForTimeout(120)
  const left = await page.locator('.i2i-preview-dlg .cmp-divider').evaluate((el) => el.style.left)
  check(parseFloat(left) > 20 && parseFloat(left) < 40, '竖线位置跟随鼠标 ≈ 30%: ' + left)
  await page.screenshot({ path: `${SHOTS}/i2i-compare-with-src.png` })
  await page.locator('.i2i-preview-dlg .el-dialog__close').first().click()
  await page.locator('.i2i-preview-dlg').waitFor({ state: 'detached', timeout: 5000 }).catch(() => {})

  // 无源图：按钮 muted → 点击触发 file input → setInputFiles → 进入对比
  await page.locator('.asset-grid .cell').nth(idxNoSrc).click()
  await page.waitForSelector('.i2i-preview-dlg .pv-actions button.pv-ico', { timeout: 8000 })
  const b2 = page.locator('.i2i-preview-dlg .pv-actions button.pv-ico:has-text("原图对比")').first()
  const mutedCls = await b2.getAttribute('class')
  check(mutedCls && mutedCls.includes('muted'), '无源图按钮带 muted 样式: ' + mutedCls)
  const inputEl = page.locator('.i2i-preview-dlg input[type="file"][hidden]').first()
  check(await inputEl.count() > 0, '隐藏 file input 存在')
  // 设置文件（显式 mimeType 确保 type 检查通过）
  const png1px = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=', 'base64')
  await inputEl.setInputFiles({ name: 'src.png', mimeType: 'image/png', buffer: png1px })
  await page.waitForTimeout(1200)
  const cmpCount = await page.locator('.i2i-preview-dlg .cmp').count()
  const compareModeOn = await page.locator('.i2i-preview-dlg .pv-actions button.pv-ico.on').count()
  log(`  .cmp 数: ${cmpCount}  .pv-ico.on 数: ${compareModeOn}`)
  check(cmpCount > 0, '上传源图后自动进入对比视图')
  await page.screenshot({ path: `${SHOTS}/i2i-compare-uploaded.png` })

  if (errors.length) { errors.slice(0, 10).forEach((e) => log('  console err:', e)); failed = true }
  else log('\n✅ 无控制台错误')
  log(failed ? '\n❌ 有断言失败' : '\n✅ 全部通过')
} catch (e) {
  failed = true
  log('\n❌ 异常:', e.message)
  await page.screenshot({ path: `${SHOTS}/i2i-compare-FAIL.png` }).catch(() => {})
} finally {
  await browser.close()
}
process.exitCode = failed ? 1 : 0
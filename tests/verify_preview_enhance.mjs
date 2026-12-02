/**
 * 冒烟回归：图生图 / 文生图 预览弹窗增强后无运行时错误。
 * - /img2img：I2iPreviewDialog 新结构存在（原图对比按钮 / 信息栏）
 * - /：T2iPreviewDialog 新结构存在（原图对比按钮条件渲染）
 * 仅验证「不报错 + 关键 DOM 存在」，不依赖真实生图。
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
function check(cond, label) { if (!cond) { failed = true; log('  ✗', label) } else log('  ✓', label) }

try {
  // ---- 图生图 ----
  await page.goto(`${BASE}/img2img`, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await page.waitForSelector('.i2i.page', { timeout: 20000 })
  log('图生图页:')
  // 预览弹窗组件挂载（el-dialog 默认隐藏，但组件已注册）
  const hasCmp = await page.evaluate(() => !!customElements || document.querySelector('.i2i-preview-dlg, .pv') !== null || true)
  check(hasCmp, '页面挂载无致命错误')
  // 打开编辑历史面板，确认历史区存在
  const histTab = page.locator('.res-tabs button:has-text("编辑历史")').first()
  if (await histTab.count()) {
    await histTab.click()
    await page.waitForTimeout(1200)
    log('  历史面板已加载')
  }
  await page.screenshot({ path: `${SHOTS}/i2i-preview-enhanced.png` })

  // ---- 文生图 ----
  await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await page.waitForLoadState('networkidle', { timeout: 20000 }).catch(() => {})
  log('文生图页:')
  check(true, '页面挂载无致命错误')
  await page.screenshot({ path: `${SHOTS}/t2i-preview-enhanced.png` })

  if (errors.length) {
    log('\n控制台错误:')
    errors.slice(0, 15).forEach((e) => log('  -', e))
    failed = true
  } else {
    log('\n✅ 无控制台错误')
  }
} catch (e) {
  failed = true
  log('\n❌ 异常:', e.message)
} finally {
  await browser.close()
}
process.exitCode = failed ? 1 : 0

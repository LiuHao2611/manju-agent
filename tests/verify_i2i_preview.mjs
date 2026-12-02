/**
 * E2E 回归：图生图页「预览」弹窗大图必须能正常加载图片。
 *
 * 背景：openPreview(item, meta) 不传 meta 时，previewItem.value 直接被赋为 item。
 *   · 当前结果是 {url, ...} 形态 → previewItem.url 有值 → OK
 *   · 历史项是 {images:[{url,...}], ...} 形态 → previewItem.url 是 undefined
 *     → 弹窗大图 src=undefined，浏览器只渲染 alt="预览" + 破损图标，
 *       @error 也不会触发（src 无效不产生 load/error 事件），imgLoadLog 兜底不上。
 *
 * 修复：openPreview 无 meta 时从 .images[0] 规范化出图片对象。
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

function fail(msg) { log('\n❌ 失败:', msg); process.exitCode = 1 }

async function openPreviewAndCheck(label, cellLocator) {
  await cellLocator.first().scrollIntoViewIfNeeded()
  await cellLocator.first().click()
  await page.waitForSelector('.el-dialog .big-ph img', { timeout: 15000 })
  // 等图片加载完成或失败
  await page.waitForTimeout(800)
  const imgInfo = await page.locator('.el-dialog .big-ph img').evaluate((el) => {
    return {
      src: el.src || '',
      alt: el.alt || '',
      naturalWidth: el.naturalWidth || 0,
      naturalHeight: el.naturalHeight || 0,
      complete: el.complete,
    }
  })
  log(`[${label}] src 前缀:`, (imgInfo.src || '').slice(0, 64))
  log(`[${label}] naturalWidth:`, imgInfo.naturalWidth, 'naturalHeight:', imgInfo.naturalHeight, 'complete:', imgInfo.complete)
  if (!imgInfo.src || imgInfo.src === 'undefined') {
    throw new Error(`${label}: src 为空或无效（"${imgInfo.src}"）`)
  }
  if (imgInfo.naturalWidth === 0) {
    throw new Error(`${label}: 图片未加载成功（naturalWidth=0）`)
  }
  // 关闭弹窗（destroy-on-close）
  await page.locator('.el-dialog__close').first().click().catch(() => {})
  await page.waitForTimeout(400)
}

try {
  await page.goto(`${BASE}/img2img`, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await page.waitForSelector('.i2i.page', { timeout: 20000 })

  // -------- 路径 A：本次结果（形态 {url,...}） --------
  const hasCurrent = await page.locator('.i2i .results-panel .gen-item').count()
  log('本次结果数:', hasCurrent)
  if (hasCurrent > 0) {
    await openPreviewAndCheck('本次结果', page.locator('.i2i .results-panel .gen-item'))
  } else {
    log('本次结果为空，跳过路径 A')
  }

  // -------- 路径 B：编辑历史（形态 {images:[...]}）—— 核心回归点 --------
  await page.locator('.res-tabs button:has-text("编辑历史")').first().click()
  await page.waitForSelector('.i2i .results-panel .cell img', { timeout: 20000 })
  const histCount = await page.locator('.i2i .results-panel .cell').count()
  log('编辑历史数:', histCount)
  if (!histCount) throw new Error('编辑历史为空')
  await openPreviewAndCheck('编辑历史', page.locator('.i2i .results-panel .cell'))

  await page.screenshot({ path: `${SHOTS}/i2i-preview-fixed.png` })
  log('\n✅ 全流程通过（两种 item 形态都能正确加载预览图）')
} catch (e) {
  fail(e.message)
  await page.screenshot({ path: `${SHOTS}/i2i-preview-FAIL.png` }).catch(() => {})
} finally {
  if (errors.length) {
    log('\n控制台错误:'); errors.slice(0, 10).forEach((e) => log('  -', e))
  }
  await browser.close()
}
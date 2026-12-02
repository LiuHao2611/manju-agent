/**
 * E2E：图生图页面「本次结果」与「编辑历史」缩略图尺寸一致性
 *
 * 根因（2026-09-02）：本次结果用 .gen-grid (auto-fill 160px + max-width 880px)，
 *                    编辑历史/回收站用 .asset-grid (repeat(3,1fr))，
 *                    同一张图在两 tab 显示大小不一致。
 * 修复：统一为 repeat(3, 1fr) gap: 12px，去掉 max-width。
 *
 * 断言：两 tab 第一个缩略图的实际渲染宽度差 ≤ 4px（CSS + 浏览器渲染精度内）。
 * 用法：node tests/verify_i2i_thumb_size.mjs（需前端 8099 + 后端 7788 已启动）
 */
import { chromium } from 'playwright'
import fs from 'node:fs'

const BASE = process.env.BASE || 'http://127.0.0.1:8099'
const SHOTS = 'shots_after'
fs.mkdirSync(SHOTS, { recursive: true })

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1280, height: 720 } })
const errors = []
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('pageerror: ' + e.message))

function fail(msg) {
  console.log('\n❌ 失败:', msg)
  process.exitCode = 1
}

try {
  await page.goto(`${BASE}/img2img`, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await page.waitForSelector('.i2i.page', { timeout: 20000 })
  console.log('1. 图生图页面已加载')

  // 切到「本次结果」
  await page.click('.res-tabs button:has-text("本次结果")')
  await page.waitForTimeout(700)
  const currentCount = await page.locator('.gen-item').count()
  console.log('2. 本次结果缩略图数量:', currentCount)
  let currentW = null
  if (currentCount) {
    const b = await page.locator('.gen-item').first().boundingBox()
    currentW = b.width
    await page.screenshot({ path: `${SHOTS}/i2i-thumb-current.png` })
  }

  // 切到「编辑历史」
  await page.click('.res-tabs button:has-text("编辑历史")')
  await page.waitForTimeout(900)
  const historyCount = await page.locator('.cell').count()
  console.log('3. 编辑历史缩略图数量:', historyCount)
  let historyW = null
  if (historyCount) {
    const b = await page.locator('.cell').first().boundingBox()
    historyW = b.width
    await page.screenshot({ path: `${SHOTS}/i2i-thumb-history.png` })
  }

  // 切到「回收站」
  await page.click('.res-tabs button:has-text("回收站")')
  await page.waitForTimeout(700)
  const trashCount = await page.locator('.cell').count()
  console.log('4. 回收站缩略图数量:', trashCount)
  let trashW = null
  if (trashCount) {
    const b = await page.locator('.cell').first().boundingBox()
    trashW = b.width
  }

  console.log('\n--- 缩略图渲染宽度 ---')
  console.log('本次结果 (.gen-item):', currentW ? currentW.toFixed(1) + 'px' : '(无数据)')
  console.log('编辑历史 (.cell):    ', historyW ? historyW.toFixed(1) + 'px' : '(无数据)')
  console.log('回收站 (.cell):      ', trashW ? trashW.toFixed(1) + 'px' : '(无数据)')

  // 断言：任意两个有数据的 tab 之间宽度差 ≤ 4px
  const widths = []
  if (currentW != null) widths.push({ name: '本次结果', w: currentW })
  if (historyW != null) widths.push({ name: '编辑历史', w: historyW })
  if (trashW != null) widths.push({ name: '回收站', w: trashW })

  if (widths.length < 2) {
    console.log(`\n⚠️ 只有一个 tab 有数据，无法对比宽度。CSS 已统一（修改前后端生效），需用户实测两 tab 同时有图。`)
  } else {
    const min = Math.min(...widths.map(x => x.w))
    const max = Math.max(...widths.map(x => x.w))
    const diff = max - min
    console.log(`\n最大宽度差: ${diff.toFixed(2)}px`)
    if (diff > 4) fail(`缩略图宽度差 ${diff.toFixed(2)}px > 4px（应 ≤4px）`)
    else console.log('\n✅ 缩略图尺寸一致（两 tab 宽度差 ≤4px）')
  }
} catch (e) {
  fail(e.message)
  await page.screenshot({ path: `${SHOTS}/i2i-thumb-FAIL.png` }).catch(() => {})
} finally {
  if (errors.length) {
    console.log('\n控制台错误:')
    errors.slice(0, 10).forEach((e) => console.log('  -', e))
  }
  await browser.close()
}
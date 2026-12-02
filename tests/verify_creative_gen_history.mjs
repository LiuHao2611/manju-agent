// 创意工坊·生成历史 端到端验证（2026-09-05）：
// 真实 UI 路径：灵感触发（主题）→ 卡片渲染 → 生成历史弹窗可见该条 → 载入复用 → 删除。
// 运行前提：前端 8099 + 后端 7788 已启动，设置页在线 LLM 已配好。
// 用法：node tests/verify_creative_gen_history.mjs
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const THEME = 'Playwright历史验证' + Date.now()

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPSErrors: true })
const page = await ctx.newPage()
const fail = (msg) => { console.log('FAIL:', msg); process.exitCode = 1 }

try {
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })

  // 1) 灵感卡 tab → 一句话主题 → 触发
  await page.locator('.tab', { hasText: '灵感卡' }).first().click()
  await page.locator('.mp', { hasText: '一句话主题' }).click()
  await page.locator('.inspire-bar textarea').fill(THEME)
  await page.locator('.inspire-bar .btn.pink').last().click()

  // 2) 等卡片渲染（在线模型，最长 120s）
  await page.locator('.icard').first().waitFor({ state: 'visible', timeout: 120000 })
  const cardCount = await page.locator('.icard').count()
  console.log('inspire cards:', cardCount)
  if (!cardCount) fail('灵感卡未渲染')

  // 3) 生成历史（现改为页头 Tab + 内联 .history-pane，不再是按钮+弹窗）
  await page.locator('.tab', { hasText: '生成历史' }).first().click()
  const dialog = page.locator('.history-pane')
  await dialog.waitFor({ state: 'visible', timeout: 10000 })
  const item = dialog.locator('.hist-item', { hasText: THEME }).first()
  await item.waitFor({ state: 'visible', timeout: 10000 })
  console.log('history item found:', await item.locator('.hist-title').innerText())

  // 4) 载入复用：关掉弹窗并渲染灵感卡
  await page.evaluate(() => { window.__n = document.querySelectorAll('.icard').length })
  await item.locator('button', { hasText: '载入' }).click()
  await page.waitForTimeout(500)
  const cardCount2 = await page.locator('.icard').count()
  console.log('cards after reuse:', cardCount2)
  if (!cardCount2) fail('载入历史后灵感卡未渲染')

  // 5) 删除该条历史（自研确认弹窗）
  await page.locator('.tab', { hasText: '生成历史' }).first().click()
  const item2 = dialog.locator('.hist-item', { hasText: THEME }).first()
  await item2.waitFor({ state: 'visible', timeout: 10000 })
  await item2.locator('button', { hasText: '删除' }).click()
  const cd = page.locator('.cd-box')
  await cd.waitFor({ state: 'visible', timeout: 5000 })
  await cd.locator('button', { hasText: '删除' }).click()
  await page.waitForTimeout(800)
  const left = await dialog.locator('.hist-item', { hasText: THEME }).count()
  console.log('items left after delete:', left)
  if (left) fail('删除后历史条目仍在')
} catch (e) {
  fail('exception: ' + (e && e.message ? e.message : e))
}

await browser.close()
if (process.exitCode) {
  console.log('GEN_HISTORY_UI_FAIL')
} else {
  console.log('GEN_HISTORY_UI_OK')
}

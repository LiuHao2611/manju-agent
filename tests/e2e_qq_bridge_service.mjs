// 服务编排页 E2E：验证 Docker 化后 5 张服务卡状态正确 + aria2 / 代码热更新 的启停与日志弹窗真的生效。
// 运行：node tests/e2e_qq_bridge_service.mjs
// 依赖：Playwright（项目已装 chromium）。控制台/页面任一报错即失败。
import { chromium } from 'playwright'
import fs from 'fs'

const BASE = 'http://127.0.0.1:8099'
const OUT = 'D:/AI/manju_agent/shots'
fs.mkdirSync(OUT, { recursive: true })

const consoleErrors = []
const pageErrors = []

const cardByName = (page, name) =>
  page.locator('.svc-card').filter({ has: page.locator('.svc-name', { hasText: name }) })

const pillText = async (card) => (await card.locator('.svc-pill').innerText()).trim()
const detailText = async (card) => (await card.locator('.svc-detail').innerText()).trim()

async function waitPill(card, want, timeout = 45000) {
  await card.locator('.svc-pill').filter({ hasText: want }).waitFor({ timeout })
}

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()) })
page.on('pageerror', (e) => pageErrors.push(String(e)))

await page.goto(BASE + '/qq-bridge', { waitUntil: 'domcontentloaded' })
await page.waitForTimeout(2500)
// 默认落在「对话」页签，服务编排在「机器人配置」页签下
await page.locator('button', { hasText: '机器人配置' }).first().click()
await page.locator('.svc-card').first().waitFor({ timeout: 30000 })
await page.waitForTimeout(2500) // 等首轮状态轮询落地

const cards = page.locator('.svc-card')
const n = await cards.count()
const initial = []
for (let i = 0; i < n; i++) {
  const c = cards.nth(i)
  initial.push({
    name: (await c.locator('.svc-name').innerText()).trim(),
    pill: (await c.locator('.svc-pill').innerText()).trim(),
    detail: await detailText(c),
  })
}
console.log('INITIAL ' + JSON.stringify(initial, null, 2))
await page.screenshot({ path: OUT + '/qq_bridge_service_initial.png', fullPage: true })

// ---------- aria2 停止 / 启动 ----------
const aria2 = cardByName(page, 'aria2')
await waitPill(aria2, '在线', 20000)

await aria2.locator('.svc-mini', { hasText: '停止' }).click()
await page.locator('.cd-box').waitFor({ timeout: 10000 })
console.log('ARIA2_CONFIRM ' + (await page.locator('.cd-box .cd-title').innerText()).trim())
await page.locator('.cd-box .btn.solid').click()
await waitPill(aria2, '离线', 45000)
console.log('ARIA2_STOPPED ' + (await pillText(aria2)) + ' | ' + (await detailText(aria2)))
await page.screenshot({ path: OUT + '/qq_bridge_service_aria2_stopped.png', fullPage: true })

await aria2.locator('.svc-mini', { hasText: '启动' }).click()
await waitPill(aria2, '在线', 45000)
console.log('ARIA2_STARTED ' + (await pillText(aria2)) + ' | ' + (await detailText(aria2)))
await page.screenshot({ path: OUT + '/qq_bridge_service_aria2_started.png', fullPage: true })

// ---------- 代码热更新 停止 / 启动 / 日志弹窗 ----------
const watch = cardByName(page, '代码热更新')
await waitPill(watch, '在线', 20000)

await watch.locator('.svc-mini', { hasText: '停止' }).click()
await page.locator('.cd-box').waitFor({ timeout: 10000 })
console.log('WATCH_CONFIRM ' + (await page.locator('.cd-box .cd-title').innerText()).trim())
await page.locator('.cd-box .btn.solid').click()
await waitPill(watch, '离线', 45000)
console.log('WATCH_STOPPED ' + (await pillText(watch)) + ' | ' + (await detailText(watch)))
await page.screenshot({ path: OUT + '/qq_bridge_service_watch_stopped.png', fullPage: true })

await watch.locator('.svc-mini', { hasText: '启动' }).click()
await waitPill(watch, '在线', 45000)
console.log('WATCH_STARTED ' + (await pillText(watch)) + ' | ' + (await detailText(watch)))

// 日志弹窗：标题应是「代码热更新 · 实时日志」，内容应出现 Watch enabled
await watch.locator('.svc-logbtn').click()
await page.locator('.qq-logmodal').waitFor({ timeout: 15000 })
const logTitle = (await page.locator('.qq-logmodal .log-title').innerText()).trim()
await page.locator('.qq-logmodal .log-body').filter({ hasText: 'Watch enabled' }).waitFor({ timeout: 30000 })
const logText = (await page.locator('.qq-logmodal .log-body').innerText()).trim()
console.log('WATCH_LOG_TITLE ' + logTitle)
console.log('WATCH_LOG_HAS_ENABLED ' + /Watch enabled/.test(logText))
await page.waitForTimeout(800)
await page.screenshot({ path: OUT + '/qq_bridge_service_watch_log.png', fullPage: true })
await page.locator('.qq-logmodal .log-x').click()

console.log('CONSOLE_ERRORS ' + JSON.stringify(consoleErrors))
console.log('PAGE_ERRORS ' + JSON.stringify(pageErrors))
await browser.close()

if (consoleErrors.length || pageErrors.length) {
  console.error('FAIL: console/page errors')
  process.exit(1)
}
if (initial.length !== 5) {
  console.error('FAIL: expected 5 service cards, got ' + initial.length)
  process.exit(2)
}
const a2 = initial.find((x) => x.name.includes('aria2'))
if (!a2 || !/RPC 6800/.test(a2.detail) || !/v1\.37\.0/.test(a2.detail)) {
  console.error('FAIL: aria2 initial detail unexpected: ' + JSON.stringify(a2))
  process.exit(3)
}
const w = initial.find((x) => x.name.includes('代码热更新'))
if (!w || w.pill !== '在线' || !/PID \d+/.test(w.detail)) {
  console.error('FAIL: watch initial card unexpected: ' + JSON.stringify(w))
  process.exit(4)
}
if (!/代码热更新/.test(logTitle)) {
  console.error('FAIL: watch log title unexpected: ' + logTitle)
  process.exit(5)
}
console.log('PASS')

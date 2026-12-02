// 创意工坊·指标展示 端到端验证（2026-09-09）：
// 真实 UI 路径：新创作 → 输入主题 → 开始 → 思考流出现 token 行 + 会话指标尾部块。
// 运行前提：前端 8099 + 后端 7788 已启动，设置页在线 LLM 已配好（需真实模型返回 usage）。
// 用法：node tests/verify_creative_metrics.mjs
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const THEME = 'Playwright指标验证' + Date.now()

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPCache: true, ignoreHTTPSErrors: true })
const page = await ctx.newPage()
const fail = (msg) => { console.log('FAIL:', msg); process.exitCode = 1 }

try {
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })

  // 1) 新创作
  await page.locator('.wb-btn.primary', { hasText: '新创作' }).first().click()
  await page.waitForTimeout(300)

  // 2) 输入主题并开始（聊天式输入：textarea.chat-area + button.chat-send）
  await page.locator('.chat-area').fill(THEME)
  await page.locator('.chat-send', { hasText: '开始创作' }).first().click()

  // 3) 等思考流第一条记录（在线模型，最长 120s）
  await page.locator('.think').first().waitFor({ state: 'visible', timeout: 120000 })
  console.log('think records appeared')

  // 4) 思考流头部应出现 token 行（.th-tok：in→out tok）+ 命中（.th-hit）
  const tokVisible = await page.locator('.think .th-tok').first().isVisible().catch(() => false)
  console.log('th-tok visible:', tokVisible)
  if (!tokVisible) fail('思考流未显示 token 行（.th-tok）')

  // 5) 会话指标已迁到思考流「每轮头部」（.wb-round-head），不再底部聚合（.wb-metrics 已移除）
  await page.locator('.wb-round-head').first().waitFor({ state: 'visible', timeout: 15000 })
  const metricText = await page.locator('.wb-round-head').first().innerText()
  console.log('metrics block text:', metricText.replace(/\n/g, ' '))
  if (!/tok/.test(metricText)) fail('会话指标块未含 token 统计')
  // 命中率仅在当轮有 cache token 时渲染（.rh-hit），无则不强制（数据依赖，不放宽断言）
  const hitExists = await page.locator('.rh-hit').first().count()
  if (hitExists && !/命中/.test(metricText)) fail('会话指标含命中率区块但未出现命中文案')

  // 6) 模型名也应出现（.th-model）
  const modelVisible = await page.locator('.think .th-model').first().isVisible().catch(() => false)
  console.log('th-model visible:', modelVisible)
  if (!modelVisible) fail('思考流未显示模型名（.th-model）')
} catch (e) {
  fail('exception: ' + (e && e.message ? e.message : e))
}

await browser.close()
if (process.exitCode) {
  console.log('CREATIVE_METRICS_UI_FAIL')
} else {
  console.log('CREATIVE_METRICS_UI_OK')
}

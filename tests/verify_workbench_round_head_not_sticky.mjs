// tests/verify_workbench_round_head_not_sticky.mjs
// 验证 .wb-round-head 已去除 position:sticky —— 滚动时第一轮头部应跟着滚走、不粘在 think-list 顶部
// 关键断言：
//   1. computed style position !== 'sticky'
//   2. 滚到底部后，第一轮 wb-round-head 的 top 应远小于 think-list.top（被滚到视口上方）
//   3. 滚回顶部后，第一轮头部应在容器顶部附近（自然位置）
import { chromium } from 'playwright'

const OK = 'WB_ROUND_HEAD_NOT_STICKY_OK'
const TARGET_TITLE = '赛马娘同人'  // _work_snapshot.db 中 3 轮 25 recs，think-list 必超 max-height 触发滚动

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPSErrors: true })
const page = await ctx.newPage()
const errs = []
page.on('pageerror', (e) => errs.push('pageerror: ' + e.message))
page.on('console', (m) => { if (m.type() === 'error') errs.push('console.error: ' + m.text()) })

await page.goto('http://127.0.0.1:8099/creative', { waitUntil: 'domcontentloaded' })
await page.waitForSelector('.think-list', { timeout: 15000 })

// 开会话库 → 选「赛马娘同人」
await page.locator('button:has-text("会话库")').first().click()
await page.locator(`text=${TARGET_TITLE}`).first().click()

// 等多轮 wb-round-head 渲染（至少 2 轮）
await page.waitForFunction(
  () => document.querySelectorAll('.wb-round-head').length >= 2,
  { timeout: 20000 }
)
const headsCount = await page.evaluate(() => document.querySelectorAll('.wb-round-head').length)
console.log('wb-round-head 数量:', headsCount)

// 断言 1：computed style position 必须是 static（非 sticky）
const cssPos = await page.evaluate(() => {
  const el = document.querySelector('.wb-round-head')
  return el ? getComputedStyle(el).position : null
})
console.log('computed position:', cssPos)
if (cssPos === 'sticky') {
  console.error('FAIL: .wb-round-head 仍是 position:sticky —— 修复未生效')
  process.exit(1)
}

// 断言 2：滚到底部后，第一轮头部应远在容器上方
const scrolled = await page.evaluate(async () => {
  const list = document.querySelector('.think-list')
  const listRect = list.getBoundingClientRect()
  const listTop = listRect.top
  list.scrollTop = list.scrollHeight
  await new Promise((r) => setTimeout(r, 200))
  const heads = document.querySelectorAll('.wb-round-head')
  const firstRect = heads[0].getBoundingClientRect()
  return {
    listTop,
    firstTop: firstRect.top,
    delta: firstRect.top - listTop,
    scrollTop: list.scrollTop,
    scrollHeight: list.scrollHeight,
    clientHeight: list.clientHeight,
    heads: heads.length,
  }
})
console.log('滚到底部:', scrolled)
if (scrolled.heads < 2) { console.error('FAIL: 渲染轮次 < 2'); process.exit(1) }
if (scrolled.scrollHeight <= scrolled.clientHeight) {
  console.error('FAIL: 内容太短未触发滚动（scrollHeight=' + scrolled.scrollHeight + '）')
  process.exit(1)
}
if (scrolled.delta > -30) {
  console.error(`FAIL: 滚到底部后第一轮头部仍在容器顶部附近 (delta=${scrolled.delta})，sticky 残留`)
  process.exit(1)
}

// 断言 3：滚回顶部后，第一轮头部应在容器顶部附近
const atTop = await page.evaluate(async () => {
  const list = document.querySelector('.think-list')
  list.scrollTop = 0
  await new Promise((r) => setTimeout(r, 150))
  const listTop = list.getBoundingClientRect().top
  const headTop = document.querySelector('.wb-round-head').getBoundingClientRect().top
  return { listTop, headTop, delta: headTop - listTop }
})
console.log('滚回顶部:', atTop)
if (Math.abs(atTop.delta) > 30) {
  console.error(`FAIL: 滚到顶后第一轮头部不在容器顶部附近 (delta=${atTop.delta})`)
  process.exit(1)
}

if (errs.length) {
  console.warn('警告 JS errors (不致命):', errs.slice(0, 5))
}
console.log(OK)
await browser.close()

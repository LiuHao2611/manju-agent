// 顶部区域（服务编排 + 密码行 + 搜索）多宽度检查：
//   1) 各宽度下 .qq-svchead / .qq-pwd 是否有横向溢出（scrollWidth > clientWidth）
//   2) 「全部停止」右边界是否超出面板右边界（用户截图里被切掉过）
//   3) 顶部块总高度（到 .qq-scroll 之前的累计高度），用于验证瘦身效果
//   4) 出 1280 / 1440 两张局部截图
// 用法：PLAYWRIGHT_BROWSERS_PATH=D:/AI/.pw-browsers node tests/_shot_qq_top.mjs
import { chromium } from 'playwright'

process.env.PLAYWRIGHT_BROWSERS_PATH ||= 'D:/AI/.pw-browsers'
const BASE = process.env.E2E_BASE || 'http://localhost:8099'

const browser = await chromium.launch()
let bad = 0

for (const w of [1920, 1600, 1440, 1280, 1080]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: 900 }, deviceScaleFactor: 1 })
  const page = await ctx.newPage()
  await page.goto(BASE + '/qq-bridge', { waitUntil: 'domcontentloaded', timeout: 60000 })
  const t = page.locator('button:has-text("机器人配置")').first()
  if (await t.count()) await t.click().catch(() => {})
  await page.waitForSelector('.svc-card', { timeout: 45000 })
  await page.waitForTimeout(600)

  const r = await page.evaluate(() => {
    const q = (s) => document.querySelector(s)
    const head = q('.qq-svchead')
    const pwd = q('.qq-pwd')
    const stopBtn = [...document.querySelectorAll('.qq-svchead-r button')].pop()
    const main = q('.qq-main')
    const scroll = q('.qq-scroll')
    const box = (el) => (el ? el.getBoundingClientRect() : null)
    return {
      headOverflow: head ? head.scrollWidth - head.clientWidth : -1,
      pwdOverflow: pwd ? pwd.scrollWidth - pwd.clientWidth : -1,
      stopRight: stopBtn ? Math.round(box(stopBtn).right) : 0,
      mainRight: main ? Math.round(box(main).right) : 0,
      topHeight: scroll ? Math.round(box(scroll).top - box(main).top) : 0,
      cardsTop: q('.qq-dash') ? Math.round(box(q('.qq-dash')).top) : 0,
      cardsH: q('.svc-card') ? Math.round(box(q('.svc-card')).height) : 0,
      pwdH: pwd ? Math.round(box(pwd).height) : 0,
    }
  })
  const overflow = r.headOverflow > 0 || r.pwdOverflow > 0 || r.stopRight > r.mainRight
  if (overflow) bad++
  console.log(
    `${String(w).padEnd(5)} ${overflow ? 'FAIL' : 'ok  '} headOv=${r.headOverflow} pwdOv=${r.pwdOverflow} ` +
      `stopRight=${r.stopRight}/${r.mainRight} topH=${r.topHeight} cardH=${r.cardsH} pwdH=${r.pwdH}`,
  )

  if (w === 1440 || w === 1280) {
    const b = await page.locator('.qq-main').boundingBox()
    await page.screenshot({
      path: `_shot_qq_top_${w}.png`,
      clip: { x: b.x - 4, y: b.y - 6, width: b.width + 8, height: Math.min(320, b.height) },
    })
  }
  await ctx.close()
}

await browser.close()
console.log(bad ? `\n${bad} 个宽度有溢出` : '\n所有宽度无溢出')
process.exit(bad ? 1 : 0)

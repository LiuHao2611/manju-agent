// 创作工作台·底部输入栏固定布局验证（2026-09-10）
// 用户要求：底部对话输入栏固定在栏底，思考流在输入栏上沿以内滚动，
// 对话增多时输入栏不被顶出视口。
// 断言（机器判定，失败退出码 1）：
//   1. .wb-center overflow hidden（不再整栏滚动）
//   2. .think-list 是真滚动容器（overflow-y auto / 有界高度）
//   3. .wb-chat 输入栏完全在 .wb-center 可视区内（bottom 不超出）
//   4. 思考流内容超高时（scrollHeight>clientHeight），输入栏位置不变
import { chromium } from 'playwright'

const BASE = process.env.BASE_URL || 'http://127.0.0.1:8099'
let failures = 0
function ok(cond, label) {
  console.log((cond ? 'PASS ' : 'FAIL ') + label)
  if (!cond) failures++
}

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1600, height: 900 } })
await ctx.addInitScript(() => { try { localStorage.clear() } catch (e) {} })
const page = await ctx.newPage()
await page.goto(BASE + '/creative', { waitUntil: 'domcontentloaded' })
await page.waitForSelector('.wb-center', { timeout: 20000 })
await page.waitForTimeout(1200)

const layout = await page.evaluate(() => {
  const center = document.querySelector('.wb-center')
  const list = document.querySelector('.think-list')
  const chat = document.querySelector('.wb-chat')
  if (!center || !list || !chat) return null
  const cs = getComputedStyle(center), ls = getComputedStyle(list)
  const cr = center.getBoundingClientRect(), chr = chat.getBoundingClientRect(), lr = list.getBoundingClientRect()
  return {
    centerOverflow: cs.overflowY,
    listOverflowY: ls.overflowY,
    listFlexGrow: ls.flexGrow,
    chatInsideCenter: chr.bottom <= cr.bottom + 1 && chr.top >= cr.top - 1,
    listBounded: lr.height <= cr.height,
    chatTop: chr.top,
    centerBottom: cr.bottom,
    listScrollable: list.scrollHeight >= list.clientHeight,
  }
})
ok(layout, '布局元素齐全（.wb-center/.think-list/.wb-chat）')
if (layout) {
  ok(layout.centerOverflow === 'hidden', `.wb-center 不整栏滚动（overflowY=${layout.centerOverflow}）`)
  ok(layout.listOverflowY === 'auto', `.think-list 是滚动容器（overflowY=${layout.listOverflowY}）`)
  ok(Number(layout.listFlexGrow) >= 1, `.think-list 撑满剩余空间（flex-grow=${layout.listFlexGrow}）`)
  ok(layout.chatInsideCenter, '输入栏完整位于中栏可视区内')
  ok(layout.listBounded, `思考流高度有界（list.height ≤ center.height）`)
}

// 第二组：思考流内容超高时输入栏位置不变（模拟"对话往下顶"）
const chatTopBefore = layout ? layout.chatTop : 0
// 找最新会话并注入大量记录导致内容超高——直接向 .think-list 塞临时节点模拟内容增高
await page.evaluate(() => {
  const list = document.querySelector('.think-list')
  for (let i = 0; i < 60; i++) {
    const d = document.createElement('div')
    d.style.height = '80px'
    d.textContent = 'stress-' + i
    d.setAttribute('data-stress', '1')
    list.appendChild(d)
  }
})
await page.waitForTimeout(400)
const after = await page.evaluate(() => {
  const center = document.querySelector('.wb-center')
  const chat = document.querySelector('.wb-chat')
  const list = document.querySelector('.think-list')
  const cr = center.getBoundingClientRect(), chr = chat.getBoundingClientRect()
  const scrolled = list.scrollTop > 0 || list.scrollHeight > list.clientHeight
  return { chatTop: chr.top, centerBottom: cr.bottom, insideCenter: chr.bottom <= cr.bottom + 1, listOverflowing: list.scrollHeight > list.clientHeight }
})
ok(after.listOverflowing, '注入压力内容后思考流内容超高（scrollHeight>clientHeight）')
ok(Math.abs(after.chatTop - chatTopBefore) < 2, `内容增高时输入栏位置不变（Δtop=${Math.abs(after.chatTop - chatTopBefore).toFixed(2)}px）`)
ok(after.insideCenter, '内容增高后输入栏仍在可视区内（不被顶出）')

// 自动跟随：跟随最新时应滚到 think-list 底部
await page.evaluate(() => {
  document.querySelectorAll('[data-stress]').forEach(el => el.remove())
})
await browser.close()
if (failures) { console.log('FIXED_INPUT_FAIL ' + failures); process.exit(1) }
console.log('FIXED_INPUT_OK')

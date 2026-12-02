// 诊断当前「对话」页签布局盒模型（重构前取证）
import { chromium } from 'playwright'

process.env.PLAYWRIGHT_BROWSERS_PATH ||= 'D:/AI/.pw-browsers'
const BASE = process.env.E2E_BASE || 'http://localhost:8099'

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1600, height: 900 } })
const page = await ctx.newPage()
page.on('pageerror', (e) => console.log('PAGEERROR', String(e).slice(0, 300)))
await page.goto(BASE + '/qq-bridge', { waitUntil: 'domcontentloaded', timeout: 60000 })
await page.waitForTimeout(9000)
await page.screenshot({ path: '_shot_chat_before.png' })

const probe = await page.evaluate(() => {
  const sel = {
    chat: '.chat',
    side: '.chat-side',
    sideSec1: '.side-sec',
    main: '.chat-main',
    head: '.chat-head',
    msgBox: '.msg-box',
    row: '.msg-row',
    body: '.msg-body',
    bubble: '.bubble',
    info: '.chat-info',
  }
  const out = {}
  for (const [k, s] of Object.entries(sel)) {
    const el = document.querySelector(s)
    if (!el) { out[k] = null; continue }
    const r = el.getBoundingClientRect()
    const cs = getComputedStyle(el)
    out[k] = {
      x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
      display: cs.display, flex: cs.flex, maxW: cs.maxWidth, padding: cs.padding, justify: cs.justifyContent, align: cs.alignItems,
    }
  }
  const rows = [...document.querySelectorAll('.msg-row')].slice(0, 3).map((el) => {
    const r = el.getBoundingClientRect()
    const b = el.querySelector('.msg-body')?.getBoundingClientRect()
    return { rowW: Math.round(r.width), bodyX: b ? Math.round(b.x - r.x) : -1, bodyW: b ? Math.round(b.width) : -1 }
  })
  return { out, rows, msgCount: document.querySelectorAll('.msg-row').length }
})
console.log(JSON.stringify(probe, null, 2))
await browser.close()

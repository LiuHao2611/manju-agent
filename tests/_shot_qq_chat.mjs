// 临时诊断 + 留证：对话页全量重构后的第一眼
// 用法：PLAYWRIGHT_BROWSERS_PATH=D:/AI/.pw-browsers node tests/_shot_qq_chat.mjs
import { chromium } from 'playwright'

process.env.PLAYWRIGHT_BROWSERS_PATH ||= 'D:/AI/.pw-browsers'
const BASE = process.env.E2E_BASE || 'http://localhost:8099'
const OUT = process.env.SHOT_PATH || '_shot_qq_chat.png'

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 2 })
const page = await ctx.newPage()
const errs = []
page.on('pageerror', (e) => errs.push(String(e).slice(0, 300)))
page.on('console', (m) => { if (m.type() === 'error') errs.push('CONSOLE ' + m.text().slice(0, 200)) })

await page.goto(BASE + '/qq-bridge', { waitUntil: 'domcontentloaded', timeout: 60000 })
const chatTab = page.locator('button:has-text("对话")').first()
if (await chatTab.count()) await chatTab.click().catch(() => {})
await page.waitForSelector('.qqc', { timeout: 30000 }).catch(() => {})
await page.waitForTimeout(9000)

const info = await page.evaluate(() => {
  const q = (s) => document.querySelector(s)
  const box = (s) => { const e = q(s); if (!e) return null; const r = e.getBoundingClientRect(); return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) } }
  const rows = [...document.querySelectorAll('.row')]
  const first = rows[0]
  return {
    root: box('.qqc'), side: box('.side'), main: box('.main'), info: box('.info'),
    msgBox: box('.msg-box'), composer: box('.composer'), ta: box('.comp-input'),
    cv: document.querySelectorAll('.cv').length,
    rows: rows.length,
    bubbles: document.querySelectorAll('.bubble').length,
    outRows: document.querySelectorAll('.row.out').length,
    inRows: rows.length - document.querySelectorAll('.row.out').length,
    headName: (q('.head-name') || {}).textContent,
    sideNames: [...document.querySelectorAll('.cv-name')].map((e) => e.textContent.trim()).slice(0, 8),
    firstRowBubbleW: first ? Math.round((first.querySelector('.bubble') || {}).getBoundingClientRect?.().width || 0) : 0,
    taDisabled: q('.comp-input') ? q('.comp-input').disabled : null,
    taPlaceholder: q('.comp-input') ? q('.comp-input').placeholder : null,
    sendDisabled: q('.send-btn') ? q('.send-btn').disabled : null,
    bodyScrollW: document.body.scrollWidth, winW: window.innerWidth,
  }
})
console.log(JSON.stringify(info, null, 1))
console.log('pageerrors:', errs.length ? errs : 'none')

await page.screenshot({ path: OUT, fullPage: false })
console.log('shot ->', OUT)
await browser.close()

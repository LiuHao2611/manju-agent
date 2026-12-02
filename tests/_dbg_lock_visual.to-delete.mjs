import { chromium } from 'playwright'
const BASE = 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:7788/api/v1'
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const b = await chromium.launch()
const ctx = await b.newContext({ viewport: { width: 1920, height: 1000 } })
const p = await ctx.newPage()
const jpost = async (path, body) => (await (await p.request.post(API + path, { data: body })).json()).data
const jget = async (path) => (await (await p.request.get(API + path)).json()).data
const jpatch = async (path, body) => (await (await p.request.patch(API + path, { data: body })).json()).data
const list = (await jget('/creative/session/list?status=&limit=50')).items
const newestBefore = list[0].session_id
const s1 = await jpost('/creative/session/create', { title: '视觉检查_锁定态', mode: '自由' })
const sid = s1.session.session_id
await jpatch('/creative/session/' + sid, { status: '已完成' })
await p.goto(BASE + '/creative', { waitUntil: 'domcontentloaded' })
await p.waitForSelector('.preset-lock', { timeout: 15000 })
await sleep(2000)
const box = await p.locator('.wb-top').boundingBox()
const clip = { x: box.x, y: Math.max(0, box.y - 6), width: box.width, height: box.height + 12 }
await p.screenshot({ path: 'd:/AI/manju_agent/.tmp/lock_top_dark.png', clip })
const st = await p.locator('.preset-lock').evaluate((el) => {
  const c = getComputedStyle(el)
  return { color: c.color, bg: c.backgroundColor, border: c.borderColor, font: c.fontSize }
})
console.log('badge style =', JSON.stringify(st))
await p.evaluate(() => { document.documentElement.classList.add('light'); document.documentElement.classList.remove('dark') })
await sleep(900)
await p.screenshot({ path: 'd:/AI/manju_agent/.tmp/lock_top_light.png', clip })
const st2 = await p.locator('.preset-lock').evaluate((el) => {
  const c = getComputedStyle(el)
  return { color: c.color, bg: c.backgroundColor, border: c.borderColor }
})
console.log('badge style(light) =', JSON.stringify(st2))
// 悬停态看一眼
await p.locator('.preset-lock').hover()
await sleep(300)
await p.screenshot({ path: 'd:/AI/manju_agent/.tmp/lock_top_light_hover.png', clip })
await p.request.delete(API + '/creative/session/' + sid)
const nb = (await jget('/creative/session/list?status=&limit=50')).items.find((x) => x.session_id === newestBefore)
if (nb) await jpatch('/creative/session/' + newestBefore, { mode: nb.mode })
await b.close()

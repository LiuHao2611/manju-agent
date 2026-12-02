import { chromium } from 'playwright'
const BASE = process.env.MANJU_WEB || 'http://127.0.0.1:8099'
const API = process.env.MANJU_API || 'http://127.0.0.1:7788/api/v1'
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const b = await chromium.launch()
const ctx = await b.newContext({ viewport: { width: 1440, height: 900 } })
const p = await ctx.newPage()
p.on('pageerror', (e) => console.log('PAGEERROR:', e.message))
const jpost = async (path, body) => (await (await p.request.post(API + path, { data: body })).json()).data
const jget = async (path) => (await (await p.request.get(API + path)).json()).data
const jpatch = async (path, body) => (await (await p.request.patch(API + path, { data: body })).json()).data

const s1 = await jpost('/creative/session/create', { title: 'DBG_' + Date.now(), mode: '自由' })
const sid = s1.session.session_id
console.log('created', sid, 'status=', s1.session.status, 'records=', s1.session.records)
await jpatch('/creative/session/' + sid, { status: '已完成' })
await p.goto(BASE + '/creative', { waitUntil: 'domcontentloaded' })
await p.waitForSelector('.su-role', { timeout: 15000 })
await sleep(2200)
console.log('title =', await p.locator('.wb-title').inputValue(),
  '| badge =', await p.locator('.preset-lock').count(),
  '| roleDisabled =', await p.locator('.su-role input').first().isDisabled().catch(() => 'ERR'))
await p.locator('.preset-lock').click()
await p.waitForSelector('.cd-box', { timeout: 6000 })
console.log('dialog title =', await p.locator('.cd-box h3, .cd-box .cd-title').allInnerTexts())
console.log('dialog buttons =', await p.locator('.cd-box button').allInnerTexts())
const before = (await jget('/creative/session/list?status=&limit=50')).items.map((s) => s.session_id)
await p.locator('.cd-box button:has-text("新建会话")').first().click()
await sleep(2500)
console.log('dialog open after click =', await p.locator('.cd-box').count())
console.log('badge after =', await p.locator('.preset-lock').count())
console.log('title after =', await p.locator('.wb-title').inputValue())
console.log('roleDisabled after =', await p.locator('.su-role input').first().isDisabled().catch(() => 'ERR'))
const after = (await jget('/creative/session/list?status=&limit=50')).items
const news = after.filter((s) => !before.includes(s.session_id))
console.log('new sessions =', news.map((s) => [s.session_id, s.title, s.status]))
console.log('newest 3 =', after.slice(0, 3).map((s) => [s.session_id, s.title, s.status]))
// 关掉下拉/弹窗后再看一次
for (const n of news) await p.request.delete(API + '/creative/session/' + n.session_id).catch(() => {})
await p.request.delete(API + '/creative/session/' + sid).catch(() => {})
await b.close()

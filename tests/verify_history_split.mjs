// 验证文生图 / 图生图历史按 type 区分 + Load More 分页（无上限截断）
// 判定方式：从后端拉全量任务，按 type 建立「图生图 / 漫画」图片 url 黑名单，
// 再比对前端历史卡片 img 的 src —— 不受分页影响（分页只影响条数不影响是否混入）。
import { chromium } from 'playwright'
import { execSync } from 'child_process'
import { writeFileSync, unlinkSync } from 'fs'
const BASE = 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:7788/api/v1'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []

function assert(cond, msg) { if (!cond) throw new Error('ASSERT FAIL: ' + msg) }
function pickParams(p) { return (p && typeof p === 'object') ? p : {} }
function firstUrl(it) {
  const imgs = it.images || (it.result && it.result.images) || []
  if (imgs.length && imgs[0] && imgs[0].url) return imgs[0].url
  return it.url || (it.result && it.result.url) || ''
}

// 1) 后端拉全量任务，分类（按 type，取代此前 params.kind 兜底）
async function fetchAllTasks() {
  const all = []
  for (let page = 1; page <= 5; page++) {
    const r = await fetch(`${API}/t2i/tasks?page=${page}&size=60`)
    const j = await r.json()
    const items = (j.data && j.data.items) || []
    all.push(...items)
    if (items.length < 60) break
  }
  return all
}

const tasks = await fetchAllTasks()
console.log('后端任务总数 =', tasks.length)

const i2iUrls = new Set()
const comicUrls = new Set()
let nEdit = 0, nComic = 0, nT2i = 0
for (const it of tasks) {
  const u = firstUrl(it)
  if (!u) continue
  const t = it.type || ''
  if (t.startsWith('i2i_')) { i2iUrls.add(u); nEdit++ }
  else if (t === 'comic') { comicUrls.add(u); nComic++ }
  else if (t.startsWith('t2i_')) { nT2i++ }
}
console.log(`分类：文生图 ${nT2i} / 图生图 ${nEdit} / 漫画 ${nComic}`)
assert(nEdit > 0, 'DB 里应至少有 1 条图生图任务（否则本测试无意义）')

// 2) 后端分页累加校验：Load More 的数据基础（page1+page2 不重叠且覆盖 total）
async function verifyPagination(type) {
  const p1 = await (await fetch(`${API}/t2i/tasks?type=${type}&page=1&size=20`)).json()
  const p2 = await (await fetch(`${API}/t2i/tasks?type=${type}&page=2&size=20`)).json()
  const i1 = (p1.data && p1.data.items) || []
  const i2 = (p2.data && p2.data.items) || []
  const pg = (p1.data && p1.data.pagination) || {}
  const total = pg.total || 0
  const ids1 = new Set(i1.map((x) => x.task_id))
  const overlap = i2.filter((x) => ids1.has(x.task_id))
  console.log(`  分页校验 type=${type}: total=${total} p1=${i1.length} p2=${i2.length} 重叠=${overlap.length}`)
  assert(overlap.length === 0, `type=${type} 分页出现重叠任务`)
  assert(i1.length + i2.length >= Math.min(total, 40), `type=${type} 分页覆盖数不足`)
  return { total, p1: i1.length, p2: i2.length }
}

const pag = await verifyPagination('t2i_local')
assert(pag.p1 === Math.min(20, pag.total), 't2i_local 第一页条数应 = min(20, total)')

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, ignoreHTTPCache: true })
const page = await ctx.newPage()
page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

async function collectHistoryImgs(url, tabText) {
  await page.goto(url, { waitUntil: 'networkidle' })
  await page.waitForTimeout(1500)
  const tab = page.locator('.res-tabs > span, .res-tabs > button').filter({ hasText: new RegExp(tabText) }).first()
  if (await tab.count() === 0) throw new Error('找不到 tab：' + tabText + '（页面结构可能变了）')
  await tab.click({ force: true })
  await page.waitForTimeout(2000)
  const activeText = await page.locator('.res-tabs .active').first().innerText().catch(() => '')
  if (!new RegExp(tabText).test(activeText)) throw new Error(`tab 未切换到「${tabText}」，当前 active=${activeText.replace(/\s+/g, ' ')}`)
  const imgs = page.locator('.asset-card img, .cell img')
  const n = await imgs.count()
  const srcs = []
  for (let i = 0; i < n; i++) srcs.push((await imgs.nth(i).getAttribute('src')) || '')
  const badge = await page.locator('.res-tabs .active small').first().innerText().catch(() => '')
  const badgeNum = parseInt(String(badge).replace(/[^\d]/g, ''), 10)
  return { srcs, n, badgeNum }
}

try {
  // 3) 文生图历史：不应出现图生图 / 漫画任务；顶部计数 >= 已渲染
  const t2i = await collectHistoryImgs(BASE + '/txt2img', '历史')
  console.log('文生图历史卡片数 =', t2i.n, ' 顶部计数 =', t2i.badgeNum)
  const leakI2i = t2i.srcs.filter((s) => i2iUrls.has(s))
  const leakComic = t2i.srcs.filter((s) => comicUrls.has(s))
  assert(leakI2i.length === 0, '文生图历史混入了图生图任务：' + JSON.stringify(leakI2i))
  assert(leakComic.length === 0, '文生图历史混入了漫画任务：' + JSON.stringify(leakComic))
  assert(t2i.n > 0, '文生图历史不应为空')
  assert(Number.isNaN(t2i.badgeNum) || t2i.badgeNum >= t2i.n, `顶部计数(${t2i.badgeNum}) 应 >= 已渲染(${t2i.n})`)
  await page.screenshot({ path: SHOT + '/history_split_t2i.png' })

  // 4) 图生图历史：每个 mode 页签只显示对应模式（之前 bug：loadHistory 传 type='i2i' 前缀，
  //    导致扩图页签下混入了高清放大的 2 条结果。修复：按当前 mode 传 type='i2i_<mode>'）
  async function i2iAt(modeKey) {
    const c = await browser.newContext({ viewport: { width: 1280, height: 720 }, ignoreHTTPCache: true })
    await c.addInitScript((m) => { localStorage.setItem('wn_i2i_mode', JSON.stringify({ mode: m })) }, modeKey)
    const p = await c.newPage()
    p.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
    p.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))
    await p.goto(BASE + '/img2img', { waitUntil: 'networkidle' })
    await p.waitForTimeout(1500)
    const tab = p.locator('.res-tabs > span, .res-tabs > button').filter({ hasText: /编辑历史/ }).first()
    await tab.click({ force: true })
    await p.waitForTimeout(2000)
    const imgs = p.locator('.asset-card img, .cell img')
    const n = await imgs.count()
    const labels = await p.locator('.cell-mode').allInnerTexts().catch(() => [])
    const badge = await p.locator('.res-tabs .active small').first().innerText().catch(() => '')
    const badgeNum = parseInt(String(badge).replace(/[^\d]/g, ''), 10)
    await p.screenshot({ path: SHOT + '/history_split_i2i_' + modeKey + '.png' })
    await c.close()
    return { n, labels, badgeNum }
  }

  const i2iUp = await i2iAt('upscale')
  console.log('图生图·高清放大 卡片数 =', i2iUp.n, ' 标签 =', [...new Set(i2iUp.labels)], ' 顶部 =', i2iUp.badgeNum)
  // 2026-09-06 改数据驱动：不硬编码条数（用户持续新增任务），改为「前端页签数 == 后端 type=i2i_upscale 实际数」
  {
    const r = await fetch(`${API}/t2i/tasks?type=i2i_upscale&page=1&size=60`).then((x) => x.json())
    const backendN = ((r.data && r.data.items) || []).length
    assert(i2iUp.n === backendN, `高清放大前端卡片数(${i2iUp.n}) 应等于后端 type=i2i_upscale 实际数(${backendN})`)
  }
  assert(i2iUp.labels.length > 0 && [...new Set(i2iUp.labels)].every((l) => l.includes('高清放大')), '高清放大页签卡片标签应为「高清放大」')

  const i2iOut = await i2iAt('outpaint')
  console.log('图生图·扩图 卡片数 =', i2iOut.n, ' 顶部 =', i2iOut.badgeNum)
  assert(i2iOut.n === 0, `扩图应为空，实际 ${i2iOut.n}（之前 bug：混入高清放大的 2 条）`)
  // 顶部计数：v-if="historyTotal" 为 0 时不渲染 small，badgeNum=NaN 也算正确
  assert(i2iOut.badgeNum === 0 || Number.isNaN(i2iOut.badgeNum), `扩图顶部计数应为 0 或 NaN（0 时不渲染），实际 ${i2iOut.badgeNum}`)

  // 5) Load More 前端累加（临时造数触发多页，验证后清理）
  await seedLoadMoreData()
  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle' })
  await page.waitForTimeout(1200)
  const tab = page.locator('.res-tabs > span, .res-tabs > button').filter({ hasText: /历史/ }).first()
  await tab.click({ force: true })
  await page.waitForTimeout(2000)
  const before = await page.locator('.asset-card img, .cell img').count()
  const lm = page.locator('.lm-btn').first()
  const lmVisible = await lm.count() > 0 && await lm.isEnabled().catch(() => false)
  if (lmVisible) {
    await lm.scrollIntoViewIfNeeded().catch(() => {})
    await lm.click({ force: true, timeout: 8000 })
    await page.waitForTimeout(5000)
    const after = await page.locator('.asset-card img, .cell img').count()
    const meta = await page.locator('.lm-meta').first().innerText().catch(() => '?')
    console.log(`  Load More: ${before} -> ${after}  meta=${meta.replace(/\s+/g, ' ')}`)
    assert(after > before, `点加载更多后渲染数应增加（${before} -> ${after}, meta=${meta}）`)
  } else {
    const meta = await page.locator('.lm-meta').first().innerText().catch(() => '?')
    console.log(`  Load More 按钮不可见（总数 ${before} 未超单页，meta=${meta.replace(/\s+/g,' ')}，跳过前端累加测试）`)
  }
  await cleanupLoadMoreData()
  await page.screenshot({ path: SHOT + '/history_split_loadmore.png' })

  console.log('HISTORY_SPLIT_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await page.screenshot({ path: SHOT + '/history_split_fail.png' }).catch(() => {})
  await cleanupLoadMoreData().catch(() => {})
  await browser.close()
  process.exit(1)
}
await browser.close()
process.exit(0)

// ---- 临时造数：插入 50 条带图 t2i_local 任务，触发多页 Load More ----
async function seedLoadMoreData() {
  const py = 'D:/AI/manju_agent/tests/_seed_lm.py'
  writeFileSync(py, `import sqlite3, json
c = sqlite3.connect(r'D:\\AI\\manju_agent\\data\\manju_app.db')
for i in range(50):
    tid = 'lm_seed_%d' % i
    params = json.dumps({'width':512,'height':512,'steps':20,'cfg':7})
    result = json.dumps({'images':[{'url':'http://127.0.0.1:8099/seed%d.png' % i}],'prompt_used':'seed'})
    c.execute("INSERT INTO image_tasks(task_id,prompt,negative_prompt,params,source,status,type,result,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
              (tid,'seed'+str(i),'',params,'local','succeeded','t2i_local',result,1700000000+i))
c.commit()
print('seeded', 50)
`)
  execSync('D:\\AI\\manju_agent\\server\\.venv\\Scripts\\python.exe ' + py, { cwd: 'D:/AI/manju_agent' })
  unlinkSync(py)
}
async function cleanupLoadMoreData() {
  const py = 'D:/AI/manju_agent/tests/_seed_lm_cleanup.py'
  writeFileSync(py, `import sqlite3
c = sqlite3.connect(r'D:\\AI\\manju_agent\\data\\manju_app.db')
c.execute("DELETE FROM image_tasks WHERE task_id LIKE 'lm_seed_%'")
c.commit()
print('cleaned')
`)
  execSync('D:\\AI\\manju_agent\\server\\.venv\\Scripts\\python.exe ' + py, { cwd: 'D:/AI/manju_agent' })
  unlinkSync(py)
}

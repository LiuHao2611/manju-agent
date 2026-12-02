// 验收：聚焦行星后，子分类词条胶囊挂在「卫星」身上
//
// 用户诉求（2026-09-06）：聚焦行星时卫星（子分类）身上没有胶囊，词条全挤在行星上。
// 期望：每颗卫星身上挂它自己子分类的词条；胶囊跟着卫星走，且不和行星上的重复。
//
// 运行：node tests/verify_galaxy_moon_chips.mjs（需 8099 前端 + 7788 后端）
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const MAX_DIST = 130   // 胶囊中心到卫星中心的像素距离上限（超出说明没"挂在卫星身上"）

const browser = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-webgl'] })
const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, ignoreHTTPCache: true })
const page = await ctx.newPage()
const errs = []
page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()) })
page.on('pageerror', (e) => errs.push('PAGEERR: ' + e.message))

let fail = false
const expect = (c, m) => { if (!c) { console.log('FAIL:', m); fail = true } else console.log('PASS:', m) }

const dbg = (fn) => page.evaluate((f) => {
  const el = document.querySelector('.galaxy-canvas')
  const d = el && el.__galaxyDebug
  return d && d[f] ? d[f]() : null
}, fn)

try {
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  await page.locator('.tab', { hasText: '词典浏览' }).first().click()
  await page.waitForTimeout(1600)

  // ---- 0. 找一颗「至少 2 颗卫星」的行星来聚焦（单卫星验证不了"每颗都有"）----
  // 注意：卫星在公转，标签每帧都在动，必须 force click（Playwright 的稳定性检查会一直超时）
  const labelCount = await page.locator('.g-planet-label').count()
  let picked = -1
  let moonLabels = []
  for (let i = 0; i < Math.min(labelCount, 10); i++) {
    await page.locator('.g-planet-label').nth(i).click({ force: true })
    await page.waitForTimeout(1500)
    moonLabels = await page.locator('.g-moon-label').allTextContents()
    if (moonLabels.length >= 2) { picked = i; break }
    await page.keyboard.press('Escape')
    await page.waitForTimeout(500)
  }
  expect(picked >= 0, `找到至少 2 颗卫星的行星（第 ${picked + 1} 个标签）`)
  if (picked < 0) throw new Error('没有多卫星的行星，无法验收')
  console.log('卫星:', JSON.stringify(moonLabels))

  // ---- 1. 卫星胶囊存在 ----
  const domMoonChips = await page.locator('.g-chip.moon-chip').count()
  expect(domMoonChips > 0, `生成了卫星胶囊 DOM（实得 ${domMoonChips}）`)

  // ---- 2. 有多少颗卫星身上真的挂上了可见胶囊 ----
  const chips = await dbg('moonChips')
  const vis = chips.filter((c) => c.opacity > 0.2)
  const subsWithChips = new Set(vis.map((c) => c.sub))
  console.log('moonChips:', JSON.stringify(chips))
  expect(subsWithChips.size >= 2,
    `至少 2 颗卫星身上有可见胶囊（实得 ${subsWithChips.size} / ${moonLabels.length} 颗卫星）`)

  // ---- 3. 胶囊确实贴在卫星身上（像素距离）----
  const far = vis.filter((c) => c.dist > MAX_DIST)
  const maxDist = vis.length ? Math.max(...vis.map((c) => c.dist)) : -1
  expect(far.length === 0,
    `所有可见卫星胶囊都贴在卫星附近 <${MAX_DIST}px（最大 ${maxDist.toFixed(0)}px，越界 ${far.length} 个）`)

  // ---- 4. 卫星胶囊与行星胶囊不重复（同一个词不出现两次）----
  const moonZh = new Set(chips.map((c) => c.zh))
  const planetZh = await page.evaluate(() => [...document.querySelectorAll('.g-chip:not(.moon-chip)')]
    .map((el) => (el.querySelector('.g-chip-zh') || {}).textContent || ''))
  const dup = planetZh.filter((z) => moonZh.has(z))
  expect(dup.length === 0, `卫星与行星胶囊词条不重复（重复 ${dup.length} 个：${JSON.stringify(dup.slice(0, 3))}）`)
  console.log(`行星胶囊 ${planetZh.length} 个 / 卫星胶囊 ${chips.length} 个（可见 ${vis.length}）`)
  // 截图前再等一帧，确保 swiftshader 在多次 force-click 后合成稳定
  await page.waitForTimeout(1800)
  await page.screenshot({ path: 'd:/AI/manju_agent/.tmp/galaxy_moon_chips.png' })

  // ---- 5. 点卫星标签聚焦子分类：只剩那一颗卫星的胶囊 ----
  // 卫星一直在公转，标签坐标每帧都在变，坐标点击会打偏 → 直接派发 click 到元素
  await page.locator('.g-moon-label').first().dispatchEvent('click')
  await page.waitForTimeout(1200)
  const chips2 = await dbg('moonChips')
  const subs2 = new Set(chips2.map((c) => c.sub))
  console.log('focusSub:', JSON.stringify([...subs2]), 'count=', chips2.length)
  expect(subs2.size === 1, `聚焦子分类后只剩该卫星的胶囊（实得 ${[...subs2].join(',')}）`)
  const vis2 = chips2.filter((c) => c.opacity > 0.2)
  expect(vis2.length >= 2, `该卫星仍挂着可见胶囊（实得 ${vis2.length}）`)
  await page.screenshot({ path: 'd:/AI/manju_agent/.tmp/galaxy_moon_chips_sub.png' })
} catch (e) { console.log('EXC:', e.message, e.stack); fail = true }
if (errs.length) console.log('console errors:', JSON.stringify(errs.slice(0, 3)))
await browser.close()
console.log(fail ? 'MOON_CHIPS_FAIL' : 'MOON_CHIPS_OK')
process.exitCode = fail ? 1 : 0

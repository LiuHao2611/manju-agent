// 验收：词典宇宙视图 - 搜索后胶囊可见 + 聚焦后胶囊可见
import { chromium } from 'playwright'
const BASE = 'http://127.0.0.1:8099'
const browser = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-webgl'] })
const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } })
const page = await ctx.newPage()
const errs = []
page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()) })
page.on('pageerror', (e) => errs.push('PAGEERR: ' + e.message))
let fail = false
const expect = (c, m) => { if (!c) { console.log('FAIL:', m); fail = true } else console.log('PASS:', m) }
try {
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  await page.locator('.tab', { hasText: '词典浏览' }).first().click()
  await page.waitForTimeout(1600)

  // ---- 搜索多匹配词（测试词库里「光」匹配 9 组） ----
  const searchInput = page.locator('input[placeholder*="搜索词条"]')
  await searchInput.fill('光')
  await page.waitForTimeout(1200)

  const hud = await page.locator('.hud-tip').textContent()
  console.log('hud:', hud)
  const chipCount = await page.locator('.g-chip').count()
  const labelCount = await page.locator('.g-planet-label').count()
  console.log('labels:', labelCount, 'chips:', chipCount)

  const sample = await page.evaluate(() => {
    return [...document.querySelectorAll('.g-chip')].slice(0, 30).map((el) => {
      const r = el.getBoundingClientRect()
      return {
        text: (el.textContent || '').trim().slice(0, 12),
        op: parseFloat(el.style.opacity || '0'),
        x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
      }
    })
  })
  const visible = sample.filter((c) => c.op > 0.4)
  const onScreen = sample.filter((c) => c.x > 0 && c.x < 1280 && c.y > 0 && c.y < 800)
  console.log('sample visible(>0.4):', visible.length, 'onScreen:', onScreen.length)
  console.log('first visible chips:', JSON.stringify(visible.slice(0, 6)))

  expect(chipCount > 0, `搜索后渲染了胶囊（实得 ${chipCount}）`)
  expect(visible.length >= 3, `至少 3 个胶囊 opacity>0.4（实得 ${visible.length}）`)
  expect(onScreen.length >= 3, `至少 3 个胶囊在视口内（实得 ${onScreen.length}）`)
  await page.screenshot({ path: 'd:/AI/manju_agent/.tmp/galaxy_search_pass.png' })

  // ---- 聚焦态：清空搜索，点击一颗星球，应出现该星球词条胶囊 ----
  await searchInput.fill('')
  await page.waitForTimeout(800)
  const beforeFocus = await page.locator('.g-chip').count()
  // 点击画布中心附近的一颗星球（取一个标签位置点击）
  const labelBox = await page.locator('.g-planet-label').first().boundingBox()
  if (labelBox) {
    await page.mouse.click(labelBox.x + labelBox.width / 2, labelBox.y + labelBox.height / 2)
  }
  await page.waitForTimeout(1000)
  const afterFocus = await page.locator('.g-chip').count()
  console.log('focus: chips before=', beforeFocus, 'after=', afterFocus)
  expect(afterFocus > 0, `聚焦星球后出现词条胶囊（实得 ${afterFocus}）`)
  await page.screenshot({ path: 'd:/AI/manju_agent/.tmp/galaxy_focus_pass.png' })
} catch (e) { console.log('EXC:', e.message, e.stack); fail = true }
if (errs.length) console.log('console errors:', JSON.stringify(errs.slice(0, 3)))
await browser.close()
console.log(fail ? 'SEARCH_FAIL' : 'SEARCH_OK')
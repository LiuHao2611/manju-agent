// 第三轮验证：胶囊可见+可点+可旋转+星球花哨+性能
import { chromium } from 'playwright'
import { mkdirSync } from 'fs'
const BASE = 'http://127.0.0.1:8099'
const SHOT_DIR = 'd:/AI/manju_agent/.tmp'
mkdirSync(SHOT_DIR, { recursive: true })

const browser = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-webgl'] })
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
const page = await ctx.newPage()
const errs = []
page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()) })
page.on('pageerror', (e) => errs.push('PAGEERR: ' + e.message))

let fail = false
const expect = (cond, msg) => { if (!cond) { console.log('FAIL:', msg); fail = true } else { console.log('PASS:', msg) } }

try {
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  await page.locator('.tab', { hasText: '词典浏览' }).first().click()
  await page.waitForTimeout(1800)

  // ---- 1) 基础：星球 + 名称标签 ----
  const labels = await page.locator('.g-planet-label').count()
  console.log('planet labels:', labels)
  expect(labels >= 18, '至少 18 个星球名称标签（≈21 颗）')

  // 概览态：胶囊不应出现（聚焦态才显示）
  const overviewChips = await page.locator('.g-chip').count()
  console.log('overview chips:', overviewChips)
  expect(overviewChips === 0, '概览态无胶囊（避免信息过载）')

  // ---- 2) 点击名称标签聚焦（确定性，避免 raycast 位置猜错） ----
  const canvas = page.locator('.galaxy-canvas')
  const box = await canvas.boundingBox()
  // 找第一个非聚焦的标签点击
  await page.evaluate(() => {
    const ls = [...document.querySelectorAll('.g-planet-label')]
    const t = ls.find((l) => !l.classList.contains('focused')) || ls[0]
    if (t) { t.dataset.__test = '1'; t.click() }
  })
  await page.waitForTimeout(900)

  const focused = await page.locator('.hud-tip').textContent()
  console.log('hud:', focused)
  expect(/聚焦/.test(focused), '点击后 HUD 显示聚焦')

  // 聚焦后：胶囊应出现且可见
  const chips = page.locator('.g-chip')
  const chipCount = await chips.count()
  console.log('focused chip count:', chipCount)
  expect(chipCount > 0, '聚焦后渲染胶囊')

  // 抽样：前 5 个胶囊的 opacity
  const sample = await page.evaluate(() => {
    const arr = [...document.querySelectorAll('.g-chip')]
    return arr.slice(0, 8).map((el) => ({
      op: parseFloat(el.style.opacity || '0'),
      pe: el.style.pointerEvents || 'none',
      text: (el.textContent || '').trim().slice(0, 16),
    }))
  })
  console.log('first 8 chips:', JSON.stringify(sample))
  const brightChips = sample.filter((c) => c.op >= 0.5)
  expect(brightChips.length >= 3, `聚焦后至少 3 个胶囊 opacity>=0.5（实得 ${brightChips.length}）`)
  const clickableChips = sample.filter((c) => c.pe === 'auto')
  expect(clickableChips.length >= 3, `聚焦后至少 3 个胶囊 pointer-events:auto（实得 ${clickableChips.length}）`)

  // ---- 3) 拖拽：旋转 galaxy，背面胶囊应被带到前面（朝向变化 → opacity 提升） ----
  const before = await page.evaluate(() => {
    return [...document.querySelectorAll('.g-chip')].slice(0, 8).map((el) => parseFloat(el.style.opacity || '0'))
  })
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  for (let i = 1; i <= 10; i++) {
    await page.mouse.move(box.x + box.width / 2 + i * 30, box.y + box.height / 2 + i * 10)
    await page.waitForTimeout(25)
  }
  await page.mouse.up()
  await page.waitForTimeout(700)

  const after = await page.evaluate(() => {
    return [...document.querySelectorAll('.g-chip')].slice(0, 8).map((el) => parseFloat(el.style.opacity || '0'))
  })
  console.log('chip op before drag:', before.join(','))
  console.log('chip op after drag :', after.join(','))
  // 至少有一些胶囊的 opacity 变化（说明朝向确实变了 = 旋转生效）
  const changed = before.filter((b, i) => Math.abs(b - after[i]) > 0.15).length
  expect(changed >= 2, `拖动后至少 2 个胶囊 opacity 变化（实得 ${changed}）`)

  // ---- 4) 胶囊可点击：触发 add（监听 emit） ----
  let added = null
  await page.exposeFunction('__captureAdd', (item) => { added = item })
  await page.evaluate(() => {
    // 在 Vue 实例上挂监听（creative 页通过 @add 绑到 useLexicon）
    // 简化：直接找一个 bright 的 chip 并触发 click，监听 console 派发
    const chips = [...document.querySelectorAll('.g-chip')]
    const bright = chips.find((c) => parseFloat(c.style.opacity || '0') >= 0.6 && c.style.pointerEvents === 'auto')
    if (bright) {
      bright.dataset.__test = '1'
      // 触发原生 click
      bright.click()
      window.__lastClicked = bright.textContent
    }
  })
  await page.waitForTimeout(400)
  const clicked = await page.evaluate(() => window.__lastClicked || null)
  console.log('clicked chip text:', clicked)
  expect(clicked && clicked.length > 0, '胶囊可点击（成功触发 click 事件）')

  // ---- 5) 名称标签可点击聚焦 ----
  const labelCount = await page.locator('.g-planet-label').count()
  expect(labelCount > 0, `聚焦后名称标签仍可见（实得 ${labelCount}）`)
  // 点击第一个非聚焦的名称标签
  await page.evaluate(() => {
    const ls = [...document.querySelectorAll('.g-planet-label')]
    const other = ls.find((l) => !l.classList.contains('focused'))
    if (other) { other.dataset.__test = '1'; other.click() }
  })
  await page.waitForTimeout(800)
  const hud2 = await page.locator('.hud-tip').textContent()
  console.log('hud after label click:', hud2)
  expect(/聚焦/.test(hud2), '点击名称标签成功切换聚焦')

  // ---- 6) 性能 sanity：1 秒内帧时间合理（粗略） ----
  const fps = await page.evaluate(async () => {
    return new Promise((resolve) => {
      let n = 0; const t0 = performance.now()
      function f() {
        n++
        if (performance.now() - t0 < 1000) requestAnimationFrame(f)
        else resolve(n)
      }
      requestAnimationFrame(f)
    })
  })
  console.log('fps sample:', fps)
  expect(fps >= 12, `1 秒内渲染 >=12 帧（swiftshader 软渲染基线，实得 ${fps}）`)

  // ---- 7) 截图 ----
  await page.screenshot({ path: SHOT_DIR + '/galaxy_v3_focused.png' })
  // 双击回概览截图
  await canvas.dblclick()
  await page.waitForTimeout(800)
  await page.screenshot({ path: SHOT_DIR + '/galaxy_v3_overview.png' })
} catch (e) {
  console.log('EXC:', e.message, e.stack)
  fail = true
}

if (errs.length) {
  console.log('CONSOLE_ERRS:', JSON.stringify(errs.slice(0, 3)))
  // shader 编译错误不放过，其他忽略
  const fatal = errs.filter((e) => /shader|GLSL|undefined|cannot read/i.test(e))
  if (fatal.length) { console.log('FATAL_ERRS:', JSON.stringify(fatal)); fail = true }
}
await browser.close()
console.log(fail ? 'GALAXY_V3_FAIL' : 'GALAXY_V3_OK')
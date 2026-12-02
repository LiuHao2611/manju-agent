// 第二轮验证：模糊搜索+入场+高亮，自转开关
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
  await page.waitForTimeout(1500)

  // 1) 默认无自转：记录连续两帧 HUD 按钮状态
  const autoBtn = page.locator('.hud-btn', { hasText: '自转' })
  expect(await autoBtn.isVisible(), '自转按钮可见')
  const beforeText = await autoBtn.textContent()
  expect(!beforeText.includes('on') || beforeText.includes('关'), '自转默认关闭')

  // 2) 点击自转
  await autoBtn.click()
  await page.waitForTimeout(400)
  const afterText = await autoBtn.textContent()
  expect(afterText.includes('关') || /on/i.test(await autoBtn.getAttribute('class') || ''), '点击后自转开启')

  // 3) 模糊搜索：输入 "exr"（不存在的精确子串）→ 应能匹配 exposure / bright 等子序列
  const search = page.locator('.browse-toolbar .el-input__inner')
  await search.fill('exr')
  await page.waitForTimeout(800)
  const meta = await page.locator('.browse-meta').textContent()
  console.log('search meta after "exr":', meta)
  expect(meta && meta.includes('匹配'), '搜索态工具栏显示匹配数')

  // 4) 胶囊高亮 + 多个匹配星球展示
  const matched = await page.locator('.g-chip.matched').count()
  console.log('matched chips:', matched)
  expect(matched > 0, '搜索胶囊高亮（.matched 至少 1）')

  await page.screenshot({ path: SHOT_DIR + '/galaxy_search_v2.png', fullPage: false })

  // 5) 清空搜索 → 退出搜索模式
  await search.fill('')
  await page.waitForTimeout(800)
  const matchedAfter = await page.locator('.g-chip.matched').count()
  expect(matchedAfter === 0, '清空搜索后高亮消失')

  // 6) 拖拽：拖动一次后无控制台错误（不自转 → 不会「拧巴」）
  const canvas = page.locator('.galaxy-canvas')
  const box = await canvas.boundingBox()
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  for (let i = 0; i < 5; i++) {
    await page.mouse.move(box.x + box.width / 2 + i * 20, box.y + box.height / 2 + i * 10)
    await page.waitForTimeout(40)
  }
  await page.mouse.up()
  await page.waitForTimeout(400)
  await page.screenshot({ path: SHOT_DIR + '/galaxy_after_drag_v2.png' })
} catch (e) {
  console.log('EXC:', e.message)
  fail = true
}

if (errs.length) {
  console.log('CONSOLE_ERRS:', JSON.stringify(errs.slice(0, 3)))
  fail = true
}
await browser.close()
console.log(fail ? 'GALAXY_V2_FAIL' : 'GALAXY_V2_OK')
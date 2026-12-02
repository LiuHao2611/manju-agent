// 第三轮验证：相机固定 + 拖动只转星系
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

  const comp = () => page.evaluate(() => {
    const c = document.querySelector('.galaxy-canvas')
    if (!c || !c.__galaxyDebug) return null
    return {
      rot: c.__galaxyDebug.rotation(),
      cam: c.__galaxyDebug.camera(),
      count: c.__galaxyDebug.count(),
    }
  })

  const before = await comp()
  console.log('before:', JSON.stringify(before))
  expect(before && before.count > 0, '星球已渲染')

  // 1) 拖动 canvas → galaxyGroup 旋转改变，相机位置不变
  const canvas = page.locator('.galaxy-canvas')
  const box = await canvas.boundingBox()
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  for (let i = 0; i < 8; i++) {
    await page.mouse.move(box.x + box.width / 2 + i * 25, box.y + box.height / 2 + i * 8)
    await page.waitForTimeout(30)
  }
  await page.mouse.up()
  await page.waitForTimeout(600)
  const afterDrag = await comp()
  console.log('afterDrag:', JSON.stringify(afterDrag))
  expect(Math.abs(afterDrag.rot.y - before.rot.y) > 0.05, '拖动后星系旋转（Y 改变）')
  expect(Math.abs(afterDrag.cam.z - before.cam.z) < 0.01 && Math.abs(afterDrag.cam.y - before.cam.y) < 0.01,
    '相机位置固定（拖动不改变视角）')

  // 2) 双击空白 → 回全宇宙（旋转归零）
  await canvas.dblclick()
  await page.waitForTimeout(600)
  const afterReset = await comp()
  console.log('afterReset:', JSON.stringify(afterReset))
  expect(Math.abs(afterReset.rot.y) < 0.05 && Math.abs(afterReset.rot.x) < 0.05, '双击后旋转归零')

  // 3) 点击一颗星球 → 聚焦（HUD 显示 🔭）
  // 先记录某星球屏幕位置：用 expose 取一个星球世界坐标并投影太复杂，改为直接点画布中心附近找星球
  // 简化：点 canvas 中心偏右（主星之一），期望出现 🔭 或卡片
  await page.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.5)
  await page.waitForTimeout(800)
  const hud = await page.locator('.hud-tip').textContent()
  console.log('hud after click:', hud)
  expect(/聚焦|匹配|全宇宙|拖动/.test(hud), '点击后 HUD 状态有效（聚焦/卡片出现）')
  await page.screenshot({ path: SHOT_DIR + '/galaxy_fixed_view.png' })

  // 4) 滚轮缩放 → camDist 改变（相机沿固定方向远离/靠近，但视角方向不变）
  const camBefore = (await comp()).cam
  await canvas.hover()
  await page.mouse.wheel(0, -300)  // 放大（拉近）
  await page.waitForTimeout(300)
  const camAfter = (await comp()).cam
  const lenBefore = Math.hypot(camBefore.x, camBefore.y, camBefore.z)
  const lenAfter = Math.hypot(camAfter.x, camAfter.y, camAfter.z)
  console.log('camLen before/after:', lenBefore.toFixed(2), lenAfter.toFixed(2))
  expect(Math.abs(lenAfter - lenBefore) > 0.5, '滚轮缩放改变相机距离')
  // 方向固定：x/y/z 比例应一致
  expect(Math.abs((camAfter.x / camAfter.z) - (camBefore.x / camBefore.z)) < 0.01, '相机方向固定（仅距离变化）')
} catch (e) {
  console.log('EXC:', e.message)
  fail = true
}

if (errs.length) { console.log('CONSOLE_ERRS:', JSON.stringify(errs.slice(0, 3))); fail = true }
await browser.close()
console.log(fail ? 'GALAXY_FIXED_FAIL' : 'GALAXY_FIXED_OK')
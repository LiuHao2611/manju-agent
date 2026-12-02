// 验证 v4：删紫色圆点 + "详情"改旋转箭头符号
import { chromium } from 'playwright'
const BASE = 'http://localhost:8099'
const SHOTS_DIR = 'D:/AI/manju_agent/.tmp'
const browser = await chromium.launch()
const page = await browser.newPage({ ignoreHTTPCache: true })
page.on('pageerror', e => console.log('PAGE_ERROR:', e.message))
let pass = true
const log = (ok, msg) => { if (!ok) pass = false; console.log((ok ? 'PASS ' : 'FAIL ') + msg) }

try {
  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.t2i .segment-tabs', { timeout: 10000 })
  const prompt = page.locator('.t2i textarea').first()
  await prompt.fill('一只猫')
  const genBtn = page.getByRole('button', { name: '开始生成' })
  if (await genBtn.count()) await genBtn.first().click({ force: true })
  await page.waitForSelector('.t2i .gp-collapsed', { timeout: 8000, state: 'visible' })
  log(true, '折叠态已渲染')

  // 1. 紫色圆点彻底删除
  const dotCount = await page.locator('.t2i .gp-dot').count()
  log(dotCount === 0, `紫色圆点 (.gp-dot) 已删除 (实际=${dotCount})`)

  // 2. toggle 是符号按钮（无文字"详情"/"收起"）
  const toggleText = await page.evaluate(() => {
    const t = document.querySelector('.gp-toggle')
    return t ? (t.textContent || '').trim() : null
  })
  log(toggleText === '' || toggleText === null, `toggle 无文字内容 (textContent="${toggleText}")`)
  const beforeContent = await page.evaluate(() => {
    const t = document.querySelector('.gp-toggle')
    return t ? getComputedStyle(t, '::before').content : null
  })
  log(beforeContent && /▾/.test(beforeContent), `toggle ::before 是箭头 ▾ (content=${beforeContent})`)

  // 3. 折叠态结构：meta + toggle 两个元素（无 dot / 无 plasma/idle）
  const structure = await page.evaluate(() => {
    const c = document.querySelector('.gp-collapsed')
    return [...c.children].map(el => el.className.split(' ').filter(Boolean).join('.'))
  })
  console.log('  折叠态 children:', structure)
  log(structure.length === 2, `idle 状态只有 2 个子元素 (meta+toggle) 实测=${structure.length}`)
  log(structure[0].includes('gp-meta') && structure[1].includes('gp-toggle'),
    `顺序正确 meta→toggle (${structure.join(', ')})`)

  // 4. 箭头旋转：open 时 gp-toggle.open::before 旋转 180deg
  const rotClosed = await page.evaluate(() => {
    const t = document.querySelector('.gp-toggle')
    return getComputedStyle(t, '::before').transform
  })
  await page.locator('.t2i .gp-toggle').click()
  await page.waitForTimeout(400)
  const hasOpen = await page.locator('.t2i .gp-toggle.open').count()
  log(hasOpen === 1, `点击后 toggle 带 open 类 (实测=${hasOpen})`)
  const rotOpen = await page.evaluate(() => {
    const t = document.querySelector('.gp-toggle.open')
    return t ? getComputedStyle(t, '::before').transform : null
  })
  console.log('  箭头旋转 transform closed:', rotClosed, '→ open:', rotOpen)
  log(rotOpen && rotOpen !== 'none' && rotOpen !== rotClosed,
    `open 时箭头旋转 (closed=${rotClosed} open=${rotOpen})`)

  // 5. 截图：折叠态（无球、符号按钮）+ 展开态（箭头旋转）
  await page.locator('.t2i .gp-toggle').click() // 收回
  await page.waitForTimeout(200)
  await page.locator('.t2i .gp-collapsed').screenshot({ path: `${SHOTS_DIR}/collapsed_v4_idle.png` })
  console.log(`SHOT ${SHOTS_DIR}/collapsed_v4_idle.png`)

  // 6. 任务中（plasma 显示）时也无圆点
  await page.evaluate(() => {
    const collapsed = document.querySelector('.gp-collapsed')
    if (!collapsed) return
    const meta = collapsed.querySelector('.gp-meta')
    const plasma = document.createElement('span')
    plasma.className = 'gp-plasma live'
    plasma.innerHTML = `<div class="gp-plasma-sphere"><span class="gp-plasma-num">8<span class="gp-plasma-of">/</span>12</span><span class="gp-plasma-cap">节点</span></div><span class="gp-plasma-ring"></span><span class="gp-plasma-particle gp-plasma-particle-1"></span><span class="gp-plasma-particle gp-plasma-particle-2"></span>`
    collapsed.insertBefore(plasma, meta)
  })
  await page.waitForTimeout(300)
  const dotInTask = await page.locator('.t2i .gp-dot').count()
  log(dotInTask === 0, `任务中状态也无紫色圆点 (实测=${dotInTask})`)
  await page.locator('.t2i .gp-collapsed').screenshot({ path: `${SHOTS_DIR}/collapsed_v4_with_plasma.png` })
  console.log(`SHOT ${SHOTS_DIR}/collapsed_v4_with_plasma.png`)

  try {
    const cancel = page.getByRole('button', { name: '取消生成' })
    if (await cancel.count()) await cancel.first().click()
  } catch (e) {}
} catch (e) {
  log(false, '异常: ' + e.message)
} finally {
  await browser.close()
}
console.log(pass ? '\nTOGGLE_V4_OK' : '\nTOGGLE_V4_FAIL')
process.exit(pass ? 0 : 1)
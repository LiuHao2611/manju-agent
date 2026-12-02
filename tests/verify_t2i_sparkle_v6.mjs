// 验证 v6：彻底无球 + 无进度条 → sparkle + aurora + chip
import { chromium } from 'playwright'
const BASE = 'http://localhost:8099'
const SHOTS_DIR = 'D:/AI/manju_agent/.tmp'
const browser = await chromium.launch()
const page = await browser.newPage({ ignoreHTTPCache: true })
let pass = true
const log = (ok, msg) => { if (!ok) pass = false; console.log((ok ? 'PASS ' : 'FAIL ') + msg) }

try {
  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.t2i .segment-tabs', { timeout: 10000 })
  await page.locator('.t2i textarea').first().fill('一只猫')
  const genBtn = page.getByRole('button', { name: '开始生成' })
  if (await genBtn.count()) await genBtn.first().click({ force: true })
  await page.waitForSelector('.t2i .gp-collapsed', { timeout: 8000, state: 'visible' })

  // 1. 彻底无球/圆点/进度条
  const ballCount = await page.locator('.t2i .gp-plasma, .t2i .gp-dot, .t2i .gp-eq, .t2i .gp-progress-line').count()
  log(ballCount === 0, `彻底无球/圆点/均衡器/进度条 (残留=${ballCount})`)

  // 2. Sparkle 3 个 SVG
  const sparkleCount = await page.locator('.t2i .gp-sparkles .sp').count()
  log(sparkleCount === 3, `Sparkle 3 个四角星 (实测=${sparkleCount})`)
  const spAnim = await page.evaluate(() => {
    const s = document.querySelector('.gp-sparkles.live .sp-1')
    return s ? getComputedStyle(s).animationName : 'NO_LIVE'
  })
  log(spAnim === 'gp-sparkle', `Sparkle 动画生效 (animationName=${spAnim})`)

  // 3. Chip 节点数芯片（v-if wfNodeTotal>0，所以当前可能不显示，是设计的）
  const chipCount = await page.locator('.t2i .gp-chip').count()
  log(chipCount <= 1, `Chip 节点数芯片 (wfNodeTotal=0 时不显示是设计，count=${chipCount})`)

  // 4. Aurora 动画在 pill 底层
  const auroraAnim = await page.evaluate(() => {
    const c = document.querySelector('.gp-collapsed')
    return c ? getComputedStyle(c, '::before').animationName : null
  })
  log(auroraAnim === 'gp-aurora', `Aurora 流光动画 (::before animationName=${auroraAnim})`)

  // 5. 状态文字 shimmer
  const statusFill = await page.evaluate(() => {
    const s = document.querySelector('.gp-status')
    return s ? getComputedStyle(s).webkitTextFillColor : null
  })
  log(statusFill === 'rgba(0, 0, 0, 0)', `状态文字透明 fill（shimmer 必需，实测=${statusFill}）`)

  // 6. pill 高度 40px
  const pillH = await page.evaluate(() => document.querySelector('.gp-collapsed').offsetHeight)
  log(pillH === 40, `pill 高度 40px (实测=${pillH})`)

  // 7. 折叠态 children（wfNodeTotal=0 时 3 个：sparkles+meta+toggle；>0 时 4 个 + chip）
  const kids = await page.evaluate(() => [...document.querySelector('.gp-collapsed').children].map(el => el.className.split(' ').filter(Boolean).join('.')))
  console.log('  折叠态 children:', kids)
  log((kids.length === 3 || kids.length === 4) && kids.every(k => ['gp-sparkles','gp-meta','gp-chip','gp-toggle'].some(p => k.startsWith(p))), `子元素结构正确 (${kids.length}个: ${kids.join(', ')})`)

  // 8. ▾ 仍工作
  const hasToggle = await page.locator('.t2i .gp-toggle').count()
  log(hasToggle === 1, `▾ 符号按钮存在`)

  // 截图
  await page.locator('.t2i .gp-collapsed').screenshot({ path: `${SHOTS_DIR}/collapsed_v6_sparkle.png` })
  console.log(`SHOT ${SHOTS_DIR}/collapsed_v6_sparkle.png`)

  try { const cancel = page.getByRole('button', { name: '取消生成' }); if (await cancel.count()) await cancel.first().click() } catch (e) {}
} catch (e) {
  log(false, '异常: ' + e.message)
} finally {
  await browser.close()
}
console.log(pass ? '\nV6_SPARKLE_OK' : '\nV6_SPARKLE_FAIL')
process.exit(pass ? 0 : 1)
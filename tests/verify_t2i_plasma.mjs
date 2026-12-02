// 验证 plasma v2 — 极简、单一主色、玻璃感、数字主角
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
  log(true, 'T2i 页面已挂载')
  const prompt = page.locator('.t2i textarea').first()
  await prompt.fill('一只猫')
  const genBtn = page.getByRole('button', { name: '开始生成' })
  if (await genBtn.count()) await genBtn.first().click()
  else log(false, '未找到「开始生成」按钮')
  await page.waitForSelector('.t2i .gp-collapsed', { timeout: 6000, state: 'visible' })
  log(true, '折叠态已渲染')

  // === 0. 实测球体位置（排查被裁问题）===
  const geom = await page.evaluate(() => {
    const s = document.querySelector('.gp-plasma-sphere')
    const p = document.querySelector('.gp-plasma')
    const c = document.querySelector('.gp-collapsed')
    const sR = s.getBoundingClientRect(), pR = p.getBoundingClientRect(), cR = c.getBoundingClientRect()
    return {
      sphere: { top: sR.top, h: sR.height, w: sR.width, yOffset: sR.top - pR.top, bottomOffset: pR.bottom - sR.bottom },
      plasma: { h: pR.height, w: pR.width },
      coll: { h: cR.height, w: cR.width }
    }
  })
  console.log('  geom:', JSON.stringify(geom))
  log(geom.sphere.yOffset >= 0 && geom.sphere.bottomOffset >= 0, `球体完全在 plasma 容器内 (上偏移=${geom.sphere.yOffset}px, 下偏移=${geom.sphere.bottomOffset}px)`)

  // === 1. 结构：只 1 环 + 2 粒子（极简，不堆料）===
  const ringCount = await page.locator('.t2i .gp-plasma-ring').count()
  log(ringCount === 1, `只 1 个环（极简不堆料）(实际=${ringCount})`)
  const particleCount = await page.locator('.t2i .gp-plasma-particle').count()
  log(particleCount === 2, `只 2 个粒子（白+淡蓝）(实际=${particleCount})`)

  // === 2. 球体是玻璃白+淡紫（不是深紫黑）===
  const sphereStyle = await page.evaluate(() => {
    const s = document.querySelector('.t2i .gp-plasma-sphere')
    if (!s) return null
    const cs = getComputedStyle(s)
    return {
      bgImage: cs.backgroundImage,
      shadow: cs.boxShadow,
      w: cs.width, h: cs.height,
      radius: cs.borderRadius
    }
  })
  log(sphereStyle && /radial-gradient/.test(sphereStyle.bgImage), `球体用 radial-gradient (${sphereStyle?.bgImage.substring(0, 80)}...)`)
  // 浅色判定：背景色含 #ffffff 或 #f4f0fc 等浅色
  log(sphereStyle && /(rgb\(255, 255, 255\)|rgb\(244, 240, 252\)|rgb\(227, 216, 245\))/.test(sphereStyle.bgImage),
    `球体是浅色玻璃球（非深紫黑） bgImage=${sphereStyle?.bgImage.match(/rgb\([^)]+\)/g)?.join(' / ')}`)
  log(sphereStyle && /inset/.test(sphereStyle.shadow), `球体有 inset 3D 阴影`)
  log(sphereStyle && sphereStyle.w === '40px' && sphereStyle.h === '40px', `球体 40×40px (数字主角) 实测=${sphereStyle?.w}×${sphereStyle?.h}`)

  // === 3. 数字是深紫黑粗体（不是白色）===
  const numStyle = await page.evaluate(() => {
    const n = document.querySelector('.t2i .gp-plasma-num')
    if (!n) return null
    const cs = getComputedStyle(n)
    return { color: cs.color, fontSize: cs.fontSize, fontWeight: cs.fontWeight, text: n.innerText.replace(/\n/g, ' ') }
  })
  // 期望颜色 rgb(58, 46, 107) = #3a2e6b（深紫黑）
  log(numStyle && /rgb\(58, 46, 107\)|rgb\(139, 31, 31\)/.test(numStyle.color), `数字颜色是深紫黑 #3a2e6b (实际: ${numStyle?.color})`)
  log(numStyle && parseFloat(numStyle.fontSize) >= 12, `数字字号 ≥12px（主角地位）实测=${numStyle?.fontSize}`)
  log(numStyle && parseInt(numStyle.fontWeight) >= 700, `数字字重 ≥700 实测=${numStyle?.fontWeight}`)
  log(numStyle && /\d+\/\d+/.test(numStyle.text), `数字显示真实节点数 (${numStyle?.text})`)

  // === 4. 环是 1px 细线 dashed（轻盈，不粗壮）===
  const ringStyle = await page.evaluate(() => {
    const r = document.querySelector('.t2i .gp-plasma-ring')
    if (!r) return null
    const cs = getComputedStyle(r)
    return {
      border: cs.border,
      borderStyle: cs.borderStyle,
      borderTopWidth: cs.borderTopWidth,
      transform: cs.transform.substring(0, 60)
    }
  })
  log(ringStyle && /1px/.test(ringStyle.borderTopWidth) && /dashed/.test(ringStyle.borderStyle),
    `环是 1px dashed 细线 (实际: ${ringStyle?.borderTopWidth} ${ringStyle?.borderStyle})`)
  log(ringStyle && /matrix3d/.test(ringStyle.transform), `环 3D 倾斜 (transform: ${ringStyle?.transform.substring(0, 30)}...)`)

  // === 5. 颜色搭配：仅 2 色（淡紫 + 白）—— 验证粒子是 白 + 淡蓝 ===
  const particleColors = await page.evaluate(() => {
    return [...document.querySelectorAll('.t2i .gp-plasma-particle')].map(p => getComputedStyle(p).backgroundColor)
  })
  console.log('  粒子颜色:', particleColors)
  const allWhitish = particleColors.every(c => {
    // 提取 rgb 数值
    const m = c.match(/rgb\((\d+),\s*(\d+),\s*(\d+)\)/)
    if (!m) return false
    const [r, g, b] = [+m[1], +m[2], +m[3]]
    // 判定是白色/淡紫（高亮 + 偏蓝紫色调）/ 偏红色（错误态）—— 都不能是鲜艳的橙/青/绿
    const isOrange = r > 200 && g > 150 && b < 100
    const isGreen = g > r && g > b && g > 150
    const isCyan = g > 150 && b > 200 && r < 150
    return !isOrange && !isGreen && !isCyan
  })
  log(allWhitish, `粒子颜色协调（无鲜艳橙/青/绿）实测=${particleColors.join(' | ')}`)

  // === 6. 球体阴影是淡紫光（不是紫黑色）===
  const shadow = sphereStyle?.shadow || ''
  log(/rgba\(160, 140, 232/.test(shadow) || /rgba\(139, 126, 216/.test(shadow),
    `球体光晕是淡紫（rgba(160,140,232...)）shadow=${shadow.substring(0, 80)}`)
  // 不应有过深的黑色光
  log(!/rgba\(30,\s*20,\s*60/.test(sphereStyle?.bgImage || ''),
    `球体无深紫黑色 (bgImage 不含 rgba(30,20,60))`)

  // === 7. 动画在跑（极简后还活着）===
  const anims = await page.evaluate(() => {
    return (document.getAnimations ? document.getAnimations() : [])
      .filter(a => a.animationName && a.animationName.startsWith('gp-'))
      .map(a => ({ name: a.animationName, currentTime: a.currentTime }))
  })
  const names = [...new Set(anims.map(a => a.name))].sort()
  console.log('  active 动画名:', names.join(', '))
  // 期望：gp-border-rotate + gp-orb-spin/pulse + gp-sphere-breathe + gp-ring-spin + gp-particle-z(×2)
  const expected = ['gp-border-rotate', 'gp-orb-pulse', 'gp-orb-spin', 'gp-particle-z', 'gp-ring-spin', 'gp-sphere-breathe']
  for (const e of expected) log(names.includes(e), `动画 ${e} 在跑`)

  // 关键动画 4 帧递增
  const samples = []
  for (let i = 0; i < 4; i++) {
    samples.push(await page.evaluate(() => {
      return (document.getAnimations ? document.getAnimations() : [])
        .filter(a => a.animationName && a.animationName.startsWith('gp-'))
        .map(a => ({ name: a.animationName, currentTime: a.currentTime }))
    }))
    await page.waitForTimeout(220)
  }
  const check = (n) => {
    const ts = samples.map(s => (s.find(a => a.name === n) || {}).currentTime)
    const ok = ts.every((v, i, arr) => i === 0 || (typeof v === 'number' && v > arr[i - 1]))
    log(ok, `${n} 4 帧 currentTime 严格递增。samples=${JSON.stringify(ts.map(v => Math.round(v)))}`)
  }
  check('gp-sphere-breathe')
  check('gp-ring-spin')
  check('gp-particle-z')

  // === 8. 折叠态尺寸不变 ===
  const box = await page.locator('.t2i .gp-collapsed').boundingBox()
  log(box && box.height >= 44 && box.height <= 50, `折叠态高度 ≈ 46px 实测=${box?.height}`)
  log(box && box.width >= 280 && box.width <= 460, `折叠态宽度 280-460px 实测=${box?.width}`)

  // === 9. 截图证据 ===
  await page.locator('.t2i .gp-collapsed').screenshot({ path: `${SHOTS_DIR}/plasma_v2_1.png` })
  await page.locator('.t2i .gp-plasma').screenshot({ path: `${SHOTS_DIR}/plasma_v2_2.png` })
  for (let i = 0; i < 4; i++) {
    await page.locator('.t2i .gp-plasma').screenshot({ path: `${SHOTS_DIR}/plasma_v2_f${i}.png` })
    await page.waitForTimeout(300)
  }
  console.log(`SHOT ${SHOTS_DIR}/plasma_v2_1.png + plasma_v2_2.png + plasma_v2_f0..3.png`)

  // 取消
  try {
    await page.locator('.t2i .gp-toggle').first().click()
    const cancel = page.getByRole('button', { name: '取消生成' })
    if (await cancel.count()) await cancel.first().click()
  } catch (e) { /* best effort */ }
} catch (e) {
  log(false, '异常: ' + e.message)
} finally {
  await browser.close()
}
console.log(pass ? '\nPLASMA_V2_OK' : '\nPLASMA_V2_FAIL')
process.exit(pass ? 0 : 1)
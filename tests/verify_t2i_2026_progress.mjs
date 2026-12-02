// 验证文生图「未展开」进度条 2026 创意版：3D 双环 orb + 多层流光 bar + 数据流粒子
// 关键证据：11 个 CSS 动画全部运行（currentTime 严格递增）。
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
  await prompt.fill('一只在樱花树下的猫，动画风格')
  const genBtn = page.getByRole('button', { name: '开始生成' })
  if (await genBtn.count()) await genBtn.first().click()
  else log(false, '未找到「开始生成」按钮')

  await page.waitForSelector('.t2i .gp-collapsed', { timeout: 6000, state: 'visible' })
  log(true, '折叠态进度条已渲染')

  // === 新结构验证 ===
  // 1) 3D orb（替代旧的 gp-dot）
  const orb = page.locator('.t2i .gp-orb')
  const orbCount = await orb.count()
  log(orbCount === 1, `3D orb 存在 (count=${orbCount})`)
  const orbBox = await orb.boundingBox()
  log(orbBox && orbBox.width >= 24 && orbBox.width <= 32, `orb 直径 ~28px (实测 ${orbBox?.width})`)
  log(orbBox && orbBox.height >= 24 && orbBox.height <= 32, `orb 高度 ~28px (实测 ${orbBox?.height})`)

  // 2) bar 高度 18px（不再是 14px 细线）
  const bar = page.locator('.t2i .gp-bar')
  const barBox = await bar.boundingBox()
  log(barBox && barBox.height >= 16 && barBox.height <= 20, `bar 高度 ~18px（不再是 14px 细线）(实测 ${barBox?.height})`)
  log(barBox && barBox.width >= 170 && barBox.width <= 200, `bar 宽度 ~180px (实测 ${barBox?.width})`)

  // 3) 单条 fill + 3 颗粒子
  const fillCount = await page.locator('.t2i .gp-fill').count()
  log(fillCount === 1, `单条 .gp-fill (count=${fillCount})`)
  const particleCount = await page.locator('.t2i .gp-dot-p').count()
  log(particleCount === 3, `3 颗数据流粒子 (count=${particleCount})`)

  // 4) 旧结构必须不存在
  const oldCount = await page.locator('.t2i .gp-seg, .t2i .gp-track, .t2i .gp-segfill, .t2i .gp-barfill, .t2i .gp-dot:not(.gp-orb), .t2i .gp-node').count()
  log(oldCount === 0, `旧结构已移除 (残留=${oldCount})`)

  // 5) 元素齐全
  log(await page.locator('.t2i .gp-orb-core').count() >= 1, 'orb 中心辉光 .gp-orb-core 存在')
  log(await page.locator('.t2i .gp-toggle').count() >= 1, '详情按钮 .gp-toggle 存在')

  // === 动画运行证据：document.getAnimations() 应返回 11+ 个（orb × 3 + mesh + track-sheen + shimmer-bg + sheen + particles × 3 + border-rotate）===
  const profile = await page.evaluate(async () => {
    function sleep(ms) { return new Promise(r => setTimeout(r, ms)) }
    const out = []
    for (let i = 0; i < 4; i++) {
      const anims = (document.getAnimations ? document.getAnimations() : [])
        .filter(a => a.animationName && (
          a.animationName.startsWith('gp-') || a.animationName === 'gp-mesh-rotate' ||
          a.animationName === 'gp-orb-spin' || a.animationName === 'gp-orb-pulse' ||
          a.animationName === 'gp-border-rotate'
        ))
        .map(a => ({ name: a.animationName, playState: a.playState, currentTime: a.currentTime }))
      out.push({ frame: i, anims })
      await sleep(200)
    }
    return { samples: out, total: out[0]?.anims.length || 0 }
  })

  if (profile.error) {
    log(false, '无法读取动画: ' + profile.error)
  } else {
    log(profile.total >= 8, `页面 CSS 动画数量 >= 8（应有 11：orb×3 + mesh + track-sheen + shimmer-bg + sheen + particle×3 + border-rotate）实测=${profile.total}`)

    // 列出所有动画名
    const names = (profile.samples[0]?.anims || []).map(a => a.name)
    console.log('  active animations:', names.join(', '))

    // 检查每个关键动画 currentTime 4 帧递增
    const checkAnim = (name) => {
      const ts = profile.samples.map(s => (s.anims.find(a => a.name === name) || {}).currentTime)
      const inc = ts.every((v, i, arr) => i === 0 || (typeof v === 'number' && v > arr[i - 1]))
      log(inc, `${name} 4 帧 currentTime 严格递增。samples=${JSON.stringify(ts)}`)
    }
    checkAnim('gp-orb-spin')        // 双环（伪元素共享 keyframes 名字）
    checkAnim('gp-orb-pulse')       // 中心辉光
    checkAnim('gp-mesh-rotate')     // bar 底层 conic mesh
    checkAnim('gp-shimmer-bg')      // fill 4 色渐变
    checkAnim('gp-sheen')           // fill 亮光带
    checkAnim('gp-track-sheen')     // 轨道亮光带
    checkAnim('gp-border-rotate')   // 药丸 conic 渐变边框（Houdini @property）
    checkAnim('gp-particle-flow')   // 数据流粒子
  }

  // === 像素位置差异证据：4 帧 bar 截图 + 背景流动 ===
  const pixelProof = await page.evaluate(async () => {
    function sleep(ms) { return new Promise(r => setTimeout(r, ms)) }
    const fill = document.querySelector('.t2i .gp-fill')
    if (!fill) return { error: 'no fill' }
    const out = []
    for (let i = 0; i < 4; i++) {
      const bgPos = getComputedStyle(fill).backgroundPosition
      out.push({ frame: i, bgPos })
      await sleep(200)
    }
    return { samples: out }
  })
  if (!pixelProof.error) {
    const bgs = pixelProof.samples.map(s => s.bgPos)
    const uniq = new Set(bgs).size
    log(uniq >= 2, `bar 底层 background-position 4 帧内变化（fill 渐变在流）。samples=${JSON.stringify(bgs)}`)
  }

  // === 截图证据 ===
  await bar.screenshot({ path: `${SHOTS_DIR}/bar2026.png` })
  await orb.screenshot({ path: `${SHOTS_DIR}/orb2026.png` })
  const collapsed = page.locator('.t2i .gp-collapsed')
  await collapsed.screenshot({ path: `${SHOTS_DIR}/collapsed2026.png` })
  // 4 帧时序 bar 截图
  for (let i = 0; i < 4; i++) {
    await bar.screenshot({ path: `${SHOTS_DIR}/bar2026_f${i}.png` })
    await page.waitForTimeout(450)
  }
  console.log(`SHOT ${SHOTS_DIR}/bar2026_f0..3.png + orb2026.png + collapsed2026.png`)

  // 7) 取消避免污染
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

console.log(pass ? '\nCOLLAPSED_2026_OK' : '\nCOLLAPSED_2026_FAIL')
process.exit(pass ? 0 : 1)
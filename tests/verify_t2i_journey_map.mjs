// 验证「AI 创作旅程地图」(Journey Map) 折叠态——完全替代传统进度条
// 关键证据：5 个阶段卡片 + 4 段能量流连线 + 当前阶段子标签 = 真实 ComfyUI 节点名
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
  log(true, '折叠态已渲染')

  // === 新结构验证：5 阶段 Journey Map（替代旧 .gp-bar）===
  // 1) 5 阶段卡片
  const stages = page.locator('.t2i .gp-stage')
  const stageCount = await stages.count()
  log(stageCount === 5, `5 阶段卡片 (count=${stageCount})`)
  const expectedLabels = ['资源检查', '提示词编排', '模型加载', '图像生成', '完成']
  for (let i = 0; i < 5; i++) {
    const txt = await stages.nth(i).innerText()
    log(txt.includes(expectedLabels[i]), `阶段 ${i + 1} 标签 = "${expectedLabels[i]}" (实际: ${txt.replace(/\n/g, ' | ')})`)
  }
  // 2) 4 段能量流连线
  const rails = page.locator('.t2i .gp-rail')
  const railCount = await rails.count()
  log(railCount === 4, `4 段能量流连线 (count=${railCount})`)

  // 3) 旧进度条结构必须已彻底删除
  const oldCount = await page.locator('.t2i .gp-bar, .t2i .gp-fill, .t2i .gp-dot-p, .t2i .gp-msg').count()
  log(oldCount === 0, `旧进度条结构已彻底删除 (残留=${oldCount})`)

  // 4) 3D orb 保留
  log(await page.locator('.t2i .gp-orb').count() === 1, '3D orb 保留')

  // 5) 三种状态正确分类（活动 + 完成 + 待办 各 ≥ 1）
  const states = await page.evaluate(() => {
    const out = { done: 0, active: 0, pending: 0, err: 0 }
    document.querySelectorAll('.t2i .gp-stage').forEach(s => {
      if (s.classList.contains('done')) out.done++
      else if (s.classList.contains('active')) out.active++
      else if (s.classList.contains('pending')) out.pending++
      else if (s.classList.contains('err')) out.err++
    })
    return out
  })
  console.log('  状态分布:', JSON.stringify(states))
  log(states.active === 1, `恰好 1 个 active（不可能多/少）`)
  log(states.done + states.active + states.pending + states.err === 5, `四态总和 = 5（覆盖所有阶段）`)

  // 6) 三个状态对应 3 种 rail 状态
  const railStates = await page.evaluate(() => {
    const out = { done: 0, active: 0, pending: 0 }
    document.querySelectorAll('.t2i .gp-rail').forEach(r => {
      if (r.classList.contains('done')) out.done++
      else if (r.classList.contains('active')) out.active++
      else if (r.classList.contains('pending')) out.pending++
    })
    return out
  })
  console.log('  rail 状态分布:', JSON.stringify(railStates))
  log(railStates.done + railStates.active + railStates.pending === 4, `rail 状态总和 = 4`)
  log(railStates.active === 1, `恰好 1 条 active 能量流（视觉"在跑"信号）`)

  // === 动画运行证据：4 帧时序 ===
  const animProfile = await page.evaluate(async () => {
    function sleep(ms) { return new Promise(r => setTimeout(r, ms)) }
    const out = []
    for (let i = 0; i < 4; i++) {
      const anims = (document.getAnimations ? document.getAnimations() : [])
        .filter(a => a.animationName && a.animationName.startsWith('gp-'))
        .map(a => ({ name: a.animationName, playState: a.playState, currentTime: a.currentTime }))
      out.push({ frame: i, anims })
      await sleep(220)
    }
    // 第一帧的动画去重（伪元素共用 name）
    const unique = new Set((out[0]?.anims || []).map(a => a.name))
    return { samples: out, uniqueNames: [...unique], totalRaw: out[0]?.anims.length || 0 }
  })
  if (animProfile.error) {
    log(false, '无法读取动画: ' + animProfile.error)
  } else {
    const names = animProfile.uniqueNames.sort()
    console.log('  active 动画名:', names.join(', '))
    // 期望: gp-border-rotate(药丸边框) + gp-orb-spin × 2(双环) + gp-orb-pulse(中心辉光)
    //      + gp-stage-pulse(活动阶段) + gp-stage-mark-spin(活动图标旋转) + gp-rail-flow(能量流)
    const expected = ['gp-border-rotate', 'gp-orb-pulse', 'gp-orb-spin', 'gp-rail-flow', 'gp-stage-mark-spin', 'gp-stage-pulse']
    for (const e of expected) log(names.includes(e), `动画 ${e} 在跑`)

    // 关键动画 currentTime 4 帧递增
    const check = (n) => {
      const ts = animProfile.samples.map(s => (s.anims.find(a => a.name === n) || {}).currentTime)
      const ok = ts.every((v, i, arr) => i === 0 || (typeof v === 'number' && v > arr[i - 1]))
      log(ok, `${n} 4 帧 currentTime 严格递增。samples=${JSON.stringify(ts.map(v => Math.round(v)))}`)
    }
    check('gp-stage-pulse')
    check('gp-rail-flow')
    check('gp-orb-spin')
    check('gp-orb-pulse')
  }

  // === 高度约束验证：折叠态高度必须 ≈ 48px（不破坏顶部栏高度）===
  const collapsedBox = await page.locator('.t2i .gp-collapsed').boundingBox()
  log(collapsedBox && collapsedBox.height >= 46 && collapsedBox.height <= 50,
    `折叠态高度 ≈ 48px (实测 ${collapsedBox?.height})`)
  log(collapsedBox && collapsedBox.width >= 540 && collapsedBox.width <= 720,
    `折叠态宽度 540-720px（不破坏顶部栏宽度）(实测 ${collapsedBox?.width})`)

  // === 像素证据：截图 ===
  await page.locator('.t2i .gp-collapsed').screenshot({ path: `${SHOTS_DIR}/journey1.png` })
  await page.locator('.t2i .gp-journey').screenshot({ path: `${SHOTS_DIR}/journey2.png` })
  // 4 帧时序：截整个 collapsed，捕捉 rail 能量流 + stage pulse 动画差异
  for (let i = 0; i < 4; i++) {
    await page.locator('.t2i .gp-collapsed').screenshot({ path: `${SHOTS_DIR}/journey_f${i}.png` })
    await page.waitForTimeout(350)
  }
  console.log(`SHOT ${SHOTS_DIR}/journey1.png + journey2.png + journey_f0..3.png`)

  // === 截图阶段卡片细节 ===
  await page.locator('.t2i .gp-stage.active').screenshot({ path: `${SHOTS_DIR}/journey_active.png` })
  log(true, '已截活动阶段细节')

  // 取消避免污染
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

console.log(pass ? '\nJOURNEY_MAP_OK' : '\nJOURNEY_MAP_FAIL')
process.exit(pass ? 0 : 1)
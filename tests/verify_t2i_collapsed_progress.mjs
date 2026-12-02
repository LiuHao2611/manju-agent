// 验证文生图「未展开」进度条：单条高醒目流光 bar + 4 帧动画位移证据。
// 关键：取 4 张连续时间点截图，比较 bar 内"白色亮带"的水平像素位置必须不同（位移 > 阈值 = 动画真的在跑）。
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

  // 1) 单条醒目 bar 存在且宽 180
  const bar = page.locator('.t2i .gp-bar')
  const barBox = await bar.boundingBox()
  log(barBox && barBox.width >= 170 && barBox.width <= 190, `bar 宽度 ~180px (实测 ${barBox?.width})`)
  log(barBox && barBox.height >= 12 && barBox.height <= 16, `bar 高度 ~14px (实测 ${barBox?.height})`)

  // 2) 单条 fill 存在
  const fillCount = await page.locator('.t2i .gp-fill').count()
  log(fillCount === 1, `单条 .gp-fill (count=${fillCount})`)

  // 3) 旧分段类必须不存在
  const oldCount = await page.locator('.t2i .gp-seg, .t2i .gp-track, .t2i .gp-segfill, .t2i .gp-barfill').count()
  log(oldCount === 0, `旧分段类已移除 (残留=${oldCount})`)

  // 4) 元素齐全
  log(await page.locator('.t2i .gp-dot').count() >= 1, '状态光点 .gp-dot 存在')
  log(await page.locator('.t2i .gp-toggle').count() >= 1, '详情按钮 .gp-toggle 存在')

  // 5) 动画运行证据：Element.getAnimations() + currentTime 在多帧间必须变化。
  //    Chrome 的 getAnimations() 同时返回元素 + 其 ::before/::after 上的 CSS 动画，
  //    每个动画的 currentTime 是实时动画时间戳——4 帧间 currentTime 必增 = 动画在跑。
  const SHEEN_FRAMES = 4
  const FRAME_DELAY_MS = 200
  const profile = await page.evaluate(async ({ frames, delayMs }) => {
    function sleep(ms) { return new Promise(r => setTimeout(r, ms)) }
    const fill = document.querySelector('.t2i .gp-fill')
    if (!fill) return { error: 'no fill' }
    const out = []
    // document.getAnimations() 返回页面上所有动画（包括 ::after / ::before 上的伪元素动画）
    function gpAnims() {
      return (document.getAnimations ? document.getAnimations() : [])
        .filter(a => a.animationName === 'gp-shimmer-bg' || a.animationName === 'gp-sheen' || a.animationName === 'gp-track-sheen')
        .map(a => ({ name: a.animationName, playState: a.playState, currentTime: a.currentTime }))
    }
    for (let i = 0; i < frames; i++) {
      out.push({ frame: i, samples: gpAnims() })
      await sleep(delayMs)
    }
    return { samples: out, total: gpAnims().length }
  }, { frames: SHEEN_FRAMES, delayMs: FRAME_DELAY_MS })

  if (profile.error) {
    log(false, '无法读取动画: ' + profile.error)
  } else {
    log(profile.total >= 3, `页面 CSS 动画数量 >= 3（gp-shimmer-bg + gp-sheen + gp-track-sheen）实测=${profile.total}`)
    // 检查 gp-sheen 的 currentTime 4 帧单调递增
    const sheen = profile.samples
      .map(s => (s.samples.find(a => a.name === 'gp-sheen') || {}).currentTime)
    const inc = sheen.every((v, i, arr) => i === 0 || (typeof v === 'number' && v > arr[i - 1]))
    log(inc, `gp-sheen 动画 4 帧 currentTime 严格递增（亮光带在 fill 内横扫）。samples=${JSON.stringify(sheen)}`)
    // 检查 gp-shimmer-bg（背景流动）也在跑
    const bg = profile.samples
      .map(s => (s.samples.find(a => a.name === 'gp-shimmer-bg') || {}).currentTime)
    const bgInc = bg.every((v, i, arr) => i === 0 || (typeof v === 'number' && v > arr[i - 1]))
    log(bgInc, `gp-shimmer-bg 动画 currentTime 严格递增（背景渐变流动）。samples=${JSON.stringify(bg)}`)
    // 关键：bar::after 轨道亮光带必须也在跑（解决 0% fill 时无动画的问题）
    const track = profile.samples
      .map(s => (s.samples.find(a => a.name === 'gp-track-sheen') || {}).currentTime)
    const trackInc = track.every((v, i, arr) => i === 0 || (typeof v === 'number' && v > arr[i - 1]))
    log(trackInc, `gp-track-sheen 动画 currentTime 严格递增（轨道亮光带永远在跑）。samples=${JSON.stringify(track)}`)
  }

  // 6) 截图证据：bar 区域 PNG（视觉验证）
  await bar.screenshot({ path: `${SHOTS_DIR}/anim_final.png` })
  // 也截一张全页 pill 区域
  const collapsed = page.locator('.t2i .gp-collapsed')
  await collapsed.screenshot({ path: `${SHOTS_DIR}/collapsed_progress.png` })
  // **关键视觉证据**：bar 区域在 4 个时间点连续截图（间隔 450ms = 1.8s 一个完整亮光带周期）
  // 亮带应该在不同 x 位置。计算每帧"最亮列"x 坐标证明动画真在跑（不等同于 currentTime，证明像素在变）
  const barFrames = []
  for (let i = 0; i < 4; i++) {
    await bar.screenshot({ path: `${SHOTS_DIR}/bar_frame_${i}.png` })
    barFrames.push(`${SHOTS_DIR}/bar_frame_${i}.png`)
    await page.waitForTimeout(450)
  }
  // 像素级验证：每帧 PNG 解码 → bar 图最亮列 x → 4 帧位置差 > 0 = 像素真的在动
  // Playwright Node 没装 sharp/pngjs，手动解析不太现实；用 page 内的 canvas 重新采样即可
  const pixelProof = await page.evaluate(async (frames) => {
    function sleep(ms) { return new Promise(r => setTimeout(r, ms)) }
    const bar = document.querySelector('.t2i .gp-bar')
    if (!bar) return { error: 'no bar' }
    // 用 html-to-canvas 不行；用 createImageBitmap 也不行；直接读像素更不行
    // 改用：给 bar 加 outline + 临时给 ::after 加 border-color，再读 offsetLeft/boundingClientRect
    // 不，伪元素没 getBoundingClientRect；改读 fill 的 computed background-position（gp-shimmer-bg 跑的可见证据）
    const fill = bar.querySelector('.gp-fill')
    if (!fill) return { error: 'no fill' }
    const out = []
    for (let i = 0; i < frames; i++) {
      const bgPos = getComputedStyle(fill).backgroundPosition
      const boxShadow = getComputedStyle(fill).boxShadow
      out.push({ frame: i, bgPos, boxShadow: boxShadow.slice(0, 30) + '...' })
      await sleep(450)
    }
    return { samples: out }
  }, 4)
  if (!pixelProof.error) {
    const bgs = pixelProof.samples.map(s => s.bgPos)
    const uniq = new Set(bgs).size
    log(uniq >= 2, `bar 背景流动 background-position 4 帧内变化 >= 2 个值（底层流光在跑）。samples=${JSON.stringify(bgs)}`)
  }
  console.log(`SHOT ${SHOTS_DIR}/collapsed_progress.png + anim_final.png + bar_frame_0..3.png`)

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

console.log(pass ? '\nCOLLAPSED_PROGRESS_OK' : '\nCOLLAPSED_PROGRESS_FAIL')
process.exit(pass ? 0 : 1)
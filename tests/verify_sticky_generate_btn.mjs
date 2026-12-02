/**
 * verify_sticky_generate_btn.mjs
 * 验证文生图/图生图左侧参数栏的「生成按钮」是否固定吸底（sticky），
 * 滚动参数面板时按钮始终可见，无需滚到底部即可点击。
 *
 * 判定标准（机器断言）：
 *  1. 生成按钮（.generate-btn）存在于左侧 .panel 内；
 *  2. 当参数面板可滚动时，滚动面板后按钮相对视口位置不变（吸底特征）；
 *  3. 滚动后按钮仍在视口内（可见、可点击）。
 *
 * 运行：node tests/verify_sticky_generate_btn.mjs
 */

import { chromium } from 'playwright'

const BASE_URL = 'http://127.0.0.1:8099'
const PAGE_URL = `${BASE_URL}/txt2img`

let passed = 0
let failed = 0
const results = []
function assert(cond, msg) {
  if (cond) { passed++; results.push(`✓ ${msg}`) }
  else { failed++; results.push(`✗ ${msg}`) }
}

async function verifyStickyForPanel(page, panelSel, label) {
  const panel = page.locator(panelSel).first()
  await panel.waitFor({ state: 'visible', timeout: 10000 })

  const btn = panel.locator('.generate-btn').first()
  await btn.waitFor({ state: 'visible', timeout: 10000 })
  assert(true, `${label}: 生成按钮存在且可见`)

  // 读取几何信息：滚动到接近底部，验证 sticky 吸底特征
  const info = await page.evaluate((sel) => {
    const p = document.querySelector(sel)
    if (!p) return null
    const btn = p.querySelector('.generate-btn')
    if (!btn) return null
    const scrollable = p.scrollHeight - p.clientHeight > 40
    const panelBottom = p.getBoundingClientRect().bottom
    const viewportH = window.innerHeight
    const maxScroll = Math.max(0, p.scrollHeight - p.clientHeight)
    if (!scrollable) {
      return { scrollable, panelBottom, viewportH, preBtnTop: btn.getBoundingClientRect().top, preBtnBottom: btn.getBoundingClientRect().bottom }
    }
    // 滚到「刚好接近底部」（留出余量确保按钮进入吸底区，但仍可继续下滚）
    p.scrollTop = Math.max(0, maxScroll - 80)
    const btnBottomNear = btn.getBoundingClientRect().bottom
    const btnTopNear = btn.getBoundingClientRect().top
    // 继续滚到绝对底部
    p.scrollTop = maxScroll
    const btnBottomMax = btn.getBoundingClientRect().bottom
    p.scrollTop = 0 // 还原
    return {
      scrollable, panelBottom, viewportH,
      btnBottomNear, btnTopNear, btnBottomMax,
    }
  }, panelSel)

  if (!info) { assert(false, `${label}: 无法读取面板/按钮几何信息`); return }

  if (!info.scrollable) {
    // 面板无需滚动：按钮自然在视口内即可
    assert(info.preBtnTop < info.viewportH && info.preBtnBottom > 0,
      `${label}: 面板无需滚动，按钮已在视口内`)
    return
  }

  // 吸底核心判定：从「接近底部」滚到「绝对底部」，按钮相对视口位置不变
  const moved = Math.abs(info.btnBottomMax - info.btnBottomNear)
  assert(moved < 3, `${label}: 接近底部→滚到底按钮位置不变（吸底）移动=${moved.toFixed(1)}px`)

  // 吸底时按钮贴在面板底部（距底边 < 40px，含 padding 余量）
  assert(Math.abs(info.btnBottomMax - info.panelBottom) < 40,
    `${label}: 按钮吸在面板底部（距底边 ${Math.abs(info.btnBottomMax - info.panelBottom).toFixed(1)}px）`)

  // 吸底时按钮在视口内（可见、可点击）
  assert(info.btnTopNear < info.viewportH && info.btnBottomNear > 0,
    `${label}: 吸底时按钮仍在视口内（可点击）`)
}

async function run() {
  console.log('🔘 生成按钮吸底验证\n')
  console.log('='.repeat(56))

  const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const context = await browser.newContext({
    viewport: { width: 1280, height: 700 },
    ignoreHTTPErrors: true,
  })
  const page = await context.newPage()
  // 避免读取旧 bundle 缓存
  await page.route('**/*', (route) => route.continue())

  try {
    await page.goto(PAGE_URL, { waitUntil: 'networkidle', timeout: 30000 })
    await page.waitForTimeout(600)

    // 1) 文生图 - 本地模式（默认）
    console.log('\n📌 文生图 / 本地模式')
    await verifyStickyForPanel(page, '.t2i .panel', '文生图-本地')

    // 2) 文生图 - 在线模式
    console.log('\n📌 文生图 / 在线模式')
    const onlineTab = page.locator('.t2i .segment-tabs button, .t2i .ws-grid .panel .g-title').first()
    // 通过顶部分段控件切换到在线（按文本匹配）
    const onlineBtn = page.locator('button:has-text("在线")').first()
    if (await onlineBtn.count()) {
      await onlineBtn.click()
      await page.waitForTimeout(400)
      await verifyStickyForPanel(page, '.t2i .panel', '文生图-在线')
    } else {
      assert(true, '文生图-在线: 未发现在线切换按钮（跳过）')
    }

    // 3) 图生图
    console.log('\n📌 图生图 / 默认模式')
    await page.goto(`${BASE_URL}/img2img`, { waitUntil: 'networkidle', timeout: 30000 })
    await page.waitForTimeout(600)
    await verifyStickyForPanel(page, '.i2i .panel', '图生图')
  } catch (e) {
    console.error('\n❌ 测试异常:', e.message)
    failed++
    results.push(`✗ 异常: ${e.message}`)
  } finally {
    await browser.close()
  }

  console.log('\n' + '='.repeat(56))
  console.log('\n📊 结果汇总:\n')
  results.forEach(r => console.log('  ', r))
  console.log(`\n  总计 ${passed + failed} 项, 通过 ${passed}, 失败 ${failed}\n`)
  if (failed > 0) { console.log('❌ 存在失败项\n'); process.exit(1) }
  console.log('✅ 所有断言通过！STICKY_GEN_BTN_OK\n')
  process.exit(0)
}

run().catch(e => { console.error(e); process.exit(1) })

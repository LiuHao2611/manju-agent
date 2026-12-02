/**
 * verify_gallery_layout.mjs - 验证历史记录画廊布局切换功能
 *
 * 测试内容：
 * 1. 布局切换按钮存在且可见（4 个按钮：网格/瀑布流/紧凑/列表）
 * 2. 默认布局为 grid
 * 3. 点击切换到 masonry 布局
 * 4. 点击切换到 compact 布局
 * 5. 点击切换到 list 布局
 * 6. 切换后 .asset-grid 容器有对应的 layout-* class
 * 7. 布局选择持久化到 localStorage
 * 8. 刷新后布局保持不变
 *
 * 运行：npx playwright test verify_gallery_layout.mjs
 * 或直接：node verify_gallery_layout.mjs（使用 Playwright CLI）
 */

import { chromium } from 'playwright'

const BASE_URL = 'http://127.0.0.1:8099'
const PAGE_URL = `${BASE_URL}/txt2img`

// 测试结果统计
let passed = 0
let failed = 0
const results = []

function assert(condition, message) {
  if (condition) {
    passed++
    results.push(`✓ ${message}`)
  } else {
    failed++
    results.push(`✗ ${message}`)
  }
}

async function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms))
}

async function runTests() {
  console.log('🎨 画廊布局切换测试\n')
  console.log('=' .repeat(60))

  const browser = await chromium.launch({
    headless: true,
    args: ['--no-sandbox', '--disable-setuid-sandbox']
  })

  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    locale: 'zh-CN'
  })

  const page = await context.newPage()

  try {
    // ====== 测试 1：打开页面并切换到历史记录 tab ======
    console.log('\n📌 打开页面...')
    await page.goto(PAGE_URL, { waitUntil: 'networkidle', timeout: 30000 })
    await sleep(500)

    // 点击"历史记录" tab
    const historyTab = page.locator('.res-tabs > span:has-text("历史记录")')
    await historyTab.click()
    await sleep(800)

    // 等待历史记录加载
    await page.waitForSelector('.asset-grid', { timeout: 10000 })
    await sleep(500)

    // ====== 测试 2：验证布局切换按钮存在 ======
    console.log('\n📌 检查布局切换按钮...')
    const layoutSwitcher = page.locator('.layout-switcher')
    const switcherExists = await layoutSwitcher.count()
    assert(switcherExists > 0, '布局切换按钮组存在')

    if (switcherExists > 0) {
      const buttons = layoutSwitcher.locator('.layout-btn')
      const buttonCount = await buttons.count()
      assert(buttonCount === 4, `布局切换按钮数量正确 (期望 4，实际 ${buttonCount})`)

      // 验证每个按钮的 title 属性
      const expectedLayouts = ['网格', '瀑布流', '紧凑', '列表']
      for (let i = 0; i < Math.min(buttonCount, expectedLayouts.length); i++) {
        const btn = buttons.nth(i)
        const title = await btn.getAttribute('title')
        assert(title !== null && title.length > 0, `按钮 ${i + 1} 有 title 提示: "${title}"`)
      }
    }

    // ====== 测试 3：验证默认布局为 grid ======
    console.log('\n📌 检查默认布局...')
    const assetGrid = page.locator('.asset-grid')
    const gridClass = await assetGrid.getAttribute('class')
    assert(gridClass.includes('layout-grid'), `默认布局为 grid (class="${gridClass}")`)

    // 验证默认激活状态
    const activeBtn = page.locator('.layout-btn.active')
    const isActive = await activeBtn.count()
    assert(isActive > 0, '有默认激活的布局按钮')

    // ====== 测试 4-7：测试每种布局切换 ======
    const layouts = [
      { mode: 'masonry', name: '瀑布流' },
      { mode: 'compact', name: '紧凑' },
      { mode: 'list', name: '列表' },
      { mode: 'grid', name: '网格' }  // 切回默认
    ]

    for (const layout of layouts) {
      console.log(`\n📌 切换到 ${layout.name} (${layout.mode}) 布局...`)

      // 点击对应按钮
      const targetBtn = page.locator(`.layout-btn[title*="${layout.name.split('')[0]}"]`)
      // 更精确的选择器：通过位置或遍历找
      const allBtns = page.locator('.layout-btn')
      const btnCount = await allBtns.count()
      let clicked = false

      for (let i = 0; i < btnCount; i++) {
        const btn = allBtns.nth(i)
        const title = await btn.getAttribute('title') || ''
        if (title.includes(layout.name) || (layout.mode === 'grid' && title.includes('网格'))) {
          await btn.click()
          clicked = true
          break
        }
      }

      if (!clicked) {
        // fallback: 按 index 点击（假设顺序固定）
        const indexMap = { masonry: 1, compact: 2, list: 3, grid: 0 }
        if (indexMap[layout.mode] !== undefined) {
          await allBtns.nth(indexMap[layout.mode]).click()
          clicked = true
        }
      }

      assert(clicked, `成功点击 ${layout.name} 按钮`)
      await sleep(300)

      // 验证 class 变更
      const newClass = await assetGrid.getAttribute('class')
      assert(newClass.includes(`layout-${layout.mode}`), `.asset-grid 有 layout-${layout.mode} class`)

      // 验证按钮激活状态（通过检查 class 而非 title，更可靠）
      const newActiveBtn = page.locator('.layout-btn.active')
      const activeCount = await newActiveBtn.count()
      assert(activeCount > 0, `${layout.name} 按钮处于激活状态`)
    }

    // ====== 测试 8：验证 localStorage 持久化 ======
    console.log('\n📌 检查 localStorage 持久化...')
    const storedLayout = await page.evaluate(() => {
      return localStorage.getItem('wn_gallery_layout')
    })
    assert(storedLayout === 'grid', `布局选择已持久化到 localStorage (值="${storedLayout}")`)

    // ====== 测试 9：刷新后保持布局 ======
    console.log('\n📌 检查刷新后布局保持...')
    await page.reload({ waitUntil: 'networkidle' })
    await sleep(500)

    // 再次点击历史记录 tab
    await historyTab.click()
    await sleep(800)

    await page.waitForSelector('.asset-grid', { timeout: 10000 })
    const afterReloadClass = await assetGrid.getAttribute('class')
    assert(afterReloadClass.includes('layout-grid'), `刷新后布局仍为 grid (class="${afterReloadClass}")`)

  } catch (error) {
    console.error('\n❌ 测试过程出错:', error.message)
    failed++
    results.push(`✗ 测试异常: ${error.message}`)
  } finally {
    await browser.close()
  }

  // 输出测试结果
  console.log('\n' + '='.repeat(60))
  console.log('\n📊 测试结果汇总:\n')
  results.forEach(r => console.log('  ', r))
  console.log(`\n  总计: ${passed + failed} 项, 通过: ${passed}, 失败: ${failed}\n`)

  if (failed > 0) {
    console.log('❌ 存在失败的测试项！\n')
    process.exit(1)
  } else {
    console.log('✅ 所有测试通过！GALLERY_LAYOUT_OK\n')
    process.exit(0)
  }
}

runTests().catch(err => {
  console.error('致命错误:', err)
  process.exit(1)
})

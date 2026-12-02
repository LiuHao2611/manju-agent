// 验证「📋 存为配方」按钮（灵感卡 tab 内，openSaveRecipe）真正落库并弹提示。
//
// 背景（2026-09-10 真实 bug）：用户点「📋 存为配方」后既无提示也无已存配方。
// 根因：openSaveRecipe 旧版只切到「我的配方」tab、不执行保存（也不弹窗）。
// 修复：openSaveRecipe 改为 await confirmSaveRecipe()（真正 push + 弹"已存为配方"）再切 tab。
//
// 判定：真实浏览器操作 + 断言，失败即非零退出。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const errors = []

function assert(cond, msg) {
  if (!cond) throw new Error('ASSERT FAIL: ' + msg)
}
const log = (s) => console.log(s)
const wait = (ms) => new Promise((r) => setTimeout(r, ms))

let browser, page
try {
  browser = await chromium.launch({ headless: true })
  page = await browser.newPage({ ignoreHTTPCache: true })
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  await wait(1500)

  // 注入组合台选词 + 一个最小 ins.result，让「灵感卡」tab 渲染出「📋 存为配方」按钮
  await page.evaluate(() => {
    const st = { selected: [
      { key: 'TEST|赛博朋克', zh: '赛博朋克', en: 'cyberpunk', hot: false, neg: false, group: '风格', sub: '测试' },
      { key: 'TEST|霓虹', zh: '霓虹', en: 'neon', hot: false, neg: false, group: '光线', sub: '测试' },
    ], activeTab: 'inspire' }
    localStorage.setItem('wn_creative_state', JSON.stringify(st))
    const ins = { result: { model: 'test', source_items: [], cards: {}, suggested_assets: [], caution: [] }, recipes: [] }
    localStorage.setItem('wn_creative_inspire', JSON.stringify(ins))
  })
  await page.reload({ waitUntil: 'networkidle' })
  await wait(1500)

  // 切到「灵感卡」tab
  await page.locator('.tab', { hasText: '灵感卡' }).first().click()
  await wait(600)

  // 「📋 存为配方」按钮应可见
  const btn = page.locator('.inspire-meta button:has-text("存为配方")')
  assert((await btn.count()) >= 1, '灵感卡 tab 内「📋 存为配方」按钮未渲染')
  await btn.click()
  await wait(400)

  // 应弹出「已存为配方」提示
  await page.waitForSelector('.cd-box:has-text("已存为配方")', { timeout: 3000 })
  log('[OK] 1) 点「📋 存为配方」后弹出「已存为配方」提示')

  // 点确定
  await page.locator('.cd-box button:has-text("确定")').click()
  await wait(400)

  // 应已切到「我的配方」tab 且列表出现 1 条
  const recipeCount = await page.locator('.recipes-pane .recipe-item').count()
  assert(recipeCount >= 1, '保存后应至少出现 1 条配方，实际 ' + recipeCount)
  log('[OK] 2) 保存后「我的配方」tab 列表出现 ' + recipeCount + ' 条')

  // localStorage 也应写入
  const lsRecipes = await page.evaluate(() => {
    const raw = localStorage.getItem('wn_creative_inspire')
    const s = raw ? JSON.parse(raw) : {}
    return s.recipes || []
  })
  assert(lsRecipes.length >= 1, '配方应已写入 localStorage wn_creative_inspire.recipes')
  log('[OK] 3) 配方已写入 localStorage（' + lsRecipes.length + ' 条）')

  // 清理：清空 localStorage 里的 recipes，避免污染
  await page.evaluate(() => {
    const raw = localStorage.getItem('wn_creative_inspire')
    const s = raw ? JSON.parse(raw) : {}
    s.recipes = []
    localStorage.setItem('wn_creative_inspire', JSON.stringify(s))
  })
  log('[OK] 4) 清理完成')

  log('=== ALL PASS: SAVE_RECIPE_BUTTON_OK ===')
} catch (e) {
  console.error('FAIL:', e.message)
  errors.push(e.message)
  if (page) {
    try { await page.screenshot({ path: 'logs/_e2e_save_recipe_button_fail.png', fullPage: true }) } catch (_) {}
  }
  process.exitCode = 1
} finally {
  if (browser) await browser.close()
  if (errors.length) {
    console.error('Errors:', errors)
    process.exit(1)
  }
}

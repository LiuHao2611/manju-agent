// 验证「创意工坊」2026-09-10 顶部标题栏删除 + 5 个按钮迁入 tab + 「保存为配方」bug 修复。
//
// 根因：旧 confirmSaveRecipe 是同步函数 + ElMessage.success，无 try/catch，push 异常时静默失败。
// 修复：async + try/catch + useConfirm().ok/alertError 显式弹窗反馈。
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
  await wait(1500)  // 等 Vue 挂载 + usePersistedState 恢复

  // ---------- 1) 顶部标题栏已删 ----------
  const craftHeadCount = await page.locator('.craft-head').count()
  assert(craftHeadCount === 0, '顶部 .craft-head 标题栏应已删除，实际仍有 ' + craftHeadCount + ' 个')

  // 顶部 h1「创意工坊」应不存在
  const topH1 = await page.locator('h1:has-text("创意工坊")').count()
  assert(topH1 === 0, '顶部 h1「创意工坊」应已删除，实际仍有 ' + topH1 + ' 个')

  log('[OK] 1) 顶部标题栏已删除')

  // ---------- 2) 5 个新 tab 全部可见 ----------
  const newTabs = [
    { text: '我的收藏', key: 'favorites' },
    { text: '我的配方', key: 'recipes' },
    { text: '生成历史', key: 'history' },
    { text: '反推入库', key: 'recall' },
    { text: '从图到故事', key: 'story' },
  ]
  for (const t of newTabs) {
    const cnt = await page.locator('.tab', { hasText: t.text }).count()
    assert(cnt >= 1, 'tab「' + t.text + '」未找到（count=' + cnt + '）')
  }
  log('[OK] 2) 5 个新 tab 全部可见：' + newTabs.map(t => t.text).join(' / '))

  // ---------- 3) 5 个 tab 可点击切换，content 可见 ----------
  for (const t of newTabs) {
    await page.locator('.tab', { hasText: t.text }).first().click()
    await wait(300)
    const pane = page.locator('.' + t.key + '-pane')
    const visible = await pane.isVisible()
    assert(visible, 'tab「' + t.text + '」点击后 pane .' + t.key + '-pane 不可见')
  }
  log('[OK] 3) 5 个 tab 切换后 pane 全部可见')

  // ---------- 4) 组合台选词 → 切到「我的配方」tab → 保存 → 验证弹窗反馈 ----------
  // 先回到词典浏览选词（简化：直接通过 localStorage 注入 craft.selected）
  await page.evaluate(() => {
    const raw = localStorage.getItem('wn_creative_state')
    const s = raw ? JSON.parse(raw) : {}
    s.selected = [
      { key: 'TEST|赛博朋克', zh: '赛博朋克', en: 'cyberpunk', hot: false, neg: false, group: '风格', sub: '测试' },
      { key: 'TEST|霓虹', zh: '霓虹', en: 'neon', hot: false, neg: false, group: '光线', sub: '测试' },
    ]
    s.activeTab = 'recipes'
    localStorage.setItem('wn_creative_state', JSON.stringify(s))
  })
  // 刷新页面让持久化生效
  await page.reload({ waitUntil: 'networkidle' })
  await wait(1500)

  // 切到「我的配方」tab
  await page.locator('.tab', { hasText: '我的配方' }).first().click()
  await wait(800)

  // 验证「组合台 2 个词条」显示
  const composeCount = await page.locator('.recipes-pane .pane-head .muted', { hasText: '组合台 2 个词条' }).count()
  assert(composeCount >= 1, '配方 tab 头部应显示「组合台 2 个词条」')

  // 填名称 + 点保存
  const input = page.locator('.recipes-pane .recipe-save input').first()
  await input.fill('E2E测试配方')
  await page.locator('.recipes-pane .recipe-save button:has-text("保存当前组合")').click()

  // 等待弹窗出现（useConfirm 的 .cd-box 弹窗）
  await page.waitForSelector('.cd-box:has-text("已存为配方")', { timeout: 3000 })
  log('[OK] 4) 保存配方后弹窗「已存为配方」出现（bug 修复确认）')

  // 点确定关弹窗
  await page.locator('.cd-box button:has-text("确定")').click()
  await wait(300)

  // 验证配方已出现在列表
  const recipeItem = await page.locator('.recipes-pane .recipe-item:has-text("E2E测试配方")').count()
  assert(recipeItem >= 1, '配方「E2E测试配方」应出现在已存配方列表')

  // 验证 localStorage 也写入了
  const lsRecipes = await page.evaluate(() => {
    const raw = localStorage.getItem('wn_creative_inspire')
    const s = raw ? JSON.parse(raw) : {}
    return s.recipes || []
  })
  const foundInLs = lsRecipes.some((r) => r.name === 'E2E测试配方')
  assert(foundInLs, '配方应已写入 localStorage wn_creative_inspire.recipes')

  log('[OK] 5) 配方已落库（页面 + localStorage 双写）')

  // ---------- 6) 清理：删除测试配方 ----------
  await page.locator('.recipes-pane .recipe-item:has-text("E2E测试配方") button:has-text("删除")').click()
  await wait(300)
  // 确认弹窗（如果用 useConfirm 二次确认，点确定）
  try {
    await page.waitForSelector('.cd-box:has-text("确认")', { timeout: 1000 })
    await page.locator('.cd-box button:has-text("确定")').click()
    await wait(300)
  } catch (_) { /* 没有二次确认就忽略 */ }

  log('[OK] 6) 清理完成')

  log('=== ALL PASS: TABS_MIGRATE_OK ===')
} catch (e) {
  console.error('FAIL:', e.message)
  errors.push(e.message)
  // 截图供排障
  if (page) {
    try { await page.screenshot({ path: 'logs/_e2e_tabs_migrate_fail.png', fullPage: true }) } catch (_) {}
  }
  process.exitCode = 1
} finally {
  if (browser) await browser.close()
  if (errors.length) {
    console.error('Errors:', errors)
    process.exit(1)
  }
}

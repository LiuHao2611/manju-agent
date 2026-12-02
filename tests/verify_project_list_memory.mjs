// 验收脚本：项目中心全局操作记忆（刷新不丢）
// 机器判定：断言失败抛错并以非零退出码结束；只读验证，不改业务代码。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []
const STORAGE_KEY = 'wn_project_list_ui'

function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

try {
  // ---- 0) 清除旧记忆，确保从干净状态开始 ----
  await page.goto(BASE + '/projects', { waitUntil: 'networkidle', timeout: 30000 })
  await page.evaluate((k) => localStorage.removeItem(k), STORAGE_KEY)
  await page.reload({ waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.pc-page', { timeout: 10000 })
  await page.waitForTimeout(300)

  // ---- 1) 切换筛选页签：全部 → 草稿 ----
  await page.click('.pc-toolbar .pc-tabs .pc-tab:text("草稿")')
  await page.waitForTimeout(200)

  // ---- 2) 切换时间页签：全部时间 → 今天 ----
  await page.click('.pc-tabs--sub .pc-tab:text("今天")')
  await page.waitForTimeout(200)

  // ---- 3) 填写搜索框 ----
  const searchInput = page.locator('.pc-search input')
  await searchInput.fill('记忆测试项目')
  await page.waitForTimeout(200)

  // ---- 4) 切换排序：最近 → 名称 ----
  // el-select 的下拉面板被 Teleport 到 body，需用 :visible 定位
  await page.click('.pc-sort .el-select__wrapper')
  await page.waitForTimeout(300)
  // 下拉选项在 body 下的 .el-select-dropdown 中（teleported）
  const nameOption = page.locator('.el-select-dropdown:visible').locator('.el-select-dropdown__item').filter({ hasText: '名称' })
  await nameOption.click({ timeout: 5000 })
  await page.waitForTimeout(300)

  // ---- 5) 切换视图模式：网格 → 列表 ----
  await page.click('.pc-toolbar__right .pc-tab:text("列表")')
  await page.waitForTimeout(200)

  await page.screenshot({ path: SHOT + '/project_list_memory_before.png' })

  // ---- 6) 刷新页面 ----
  await page.reload({ waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.pc-page', { timeout: 10000 })
  await page.waitForTimeout(500)

  // ---- 7) 断言：筛选页签记住"草稿" ----
  const activeFilter = await page.$eval('.pc-toolbar .pc-tabs:first-of-type .pc-tab.active', (el) => el.textContent.trim())
  assert(activeFilter === '草稿', '筛选页签应记住"草稿"，实际 "' + activeFilter + '"')

  // ---- 8) 断言：时间页签记住"今天" ----
  const activeDate = await page.$eval('.pc-tabs--sub .pc-tab.active', (el) => el.textContent.trim())
  assert(activeDate === '今天', '时间页签应记住"今天"，实际 "' + activeDate + '"')

  // ---- 9) 断言：搜索框记住内容 ----
  const searchVal = await searchInput.inputValue()
  assert(searchVal === '记忆测试项目', '搜索框应记住"记忆测试项目"，实际 "' + searchVal + '"')

  // ---- 10) 断言：排序记住"名称" ----
  // Element Plus el-select 的选中值可能在 .el-select__selected-item span 或 input 中
  const sortVal = await page.evaluate(() => {
    const sel = document.querySelector('.pc-sort')
    if (!sel) return 'NO SELECTOR'
    // 尝试多种可能的值显示位置
    const span = sel.querySelector('.el-select__selected-item span')
    if (span && span.textContent.trim()) return span.textContent.trim()
    const item = sel.querySelector('.el-select__selected-item')
    if (item && item.textContent.trim()) return item.textContent.trim()
    const input = sel.querySelector('input')
    return input ? 'input=' + input.value : 'NOT_FOUND'
  })
  assert(sortVal === '名称' || sortVal.includes('名称'), '排序应记住"名称"，实际 "' + sortVal + '"')

  // ---- 11) 断言：视图模式记住"列表"（检查按钮 active 状态，不依赖列表是否有数据） ----
  const listBtnActive = await page.$eval('.pc-toolbar__right .pc-tab:text("列表")', (el) => el.classList.contains('active'))
  assert(listBtnActive, '视图模式应记住"列表"（按钮应有 active 类）')

  // ---- 12) 断言：localStorage 存在持久化 key 且包含所有字段 ----
  const stored = await page.evaluate((k) => {
    const raw = localStorage.getItem(k)
    if (!raw) return null
    try { return JSON.parse(raw) } catch { return null }
  }, STORAGE_KEY)
  assert(stored !== null, 'localStorage 应存在 ' + STORAGE_KEY + ' 键')
  assert(stored.filter === 'draft', '持久化 filter 应为 draft，实际 ' + stored.filter)
  assert(stored.dateFilter === 'today', '持久化 dateFilter 应为 today，实际 ' + stored.dateFilter)
  assert(stored.search === '记忆测试项目', '持久化 search 应匹配，实际 ' + stored.search)
  assert(stored.sortBy === 'name', '持久化 sortBy 应为 name，实际 ' + stored.sortBy)
  assert(stored.viewMode === 'list', '持久化 viewMode 应为 list，实际 ' + stored.viewMode)

  await page.screenshot({ path: SHOT + '/project_list_memory_after.png' })

  // ---- 13) 恢复默认值（清理测试副作用）----
  await page.evaluate((k) => localStorage.removeItem(k), STORAGE_KEY)

  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('PROJECT_LIST_MEMORY_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await browser.close()
  process.exit(1)
}
await browser.close()

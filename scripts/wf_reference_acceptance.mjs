// wf_reference_acceptance.mjs — Warframe 页签「口令对照表 / 战甲外号对照表」验收
// 机器判定：任一断言失败即 throw → 进程非零退出（符合 DONE-01 验收门禁）。
// 覆盖：深 / 浅双主题自适应 + 数据渲染 + 过滤 + 控制台零功能性错误。
import { chromium } from 'playwright'
import fs from 'node:fs'

const BASE = 'http://127.0.0.1:8099'
const OUT = 'docs/shots'
// 战甲外号对照表战甲行数（普通 66 + Prime/特殊 15）；新增战甲后同步调整本常量
const EXPECTED_FRAMES = 81
fs.mkdirSync(OUT, { recursive: true })

const consoleErrors = []
const pageErrors = []

function assert(cond, msg) {
  if (!cond) throw new Error('ASSERT FAILED: ' + msg)
  console.log('  ✓ ' + msg)
}
// 计算背景亮度（0~255），>200 视为浅色，<80 视为深色
function brightness(rgb) {
  const m = rgb.match(/(\d+),\s*(\d+),\s*(\d+)/)
  if (!m) return -1
  return (Number(m[1]) + Number(m[2]) + Number(m[3])) / 3
}

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1680, height: 980 }, deviceScaleFactor: 1 })
ctx.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()) })
ctx.on('pageerror', (e) => pageErrors.push(String(e)))
await ctx.route('**/*', async (r) => {
  await r.continue({ headers: { ...r.request().headers(), 'cache-control': 'no-cache' } })
})
const page = await ctx.newPage()

const shot = async (name) => {
  await page.screenshot({ path: `${OUT}/${name}.png` })
  console.log('  saved ' + `${OUT}/${name}.png`)
}

try {
  console.log('[1] 打开 /qq-bridge 并切到 Warframe 页签（默认深色）')
  await page.goto(`${BASE}/qq-bridge`, { waitUntil: 'domcontentloaded' })
  const wfTab = page.getByRole('button', { name: /Warframe/ }).first()
  await wfTab.waitFor({ state: 'visible', timeout: 20000 })
  await wfTab.click()
  await page.waitForSelector('.wf-admin', { timeout: 15000 })
  await page.waitForTimeout(800)
  await shot('wf_commands')

  const darkBg = await page.locator('.wf-admin').evaluate((el) => getComputedStyle(el).backgroundColor)
  assert(brightness(darkBg) < 80, `深色主题 .wf-admin 背景为深色（亮度 ${brightness(darkBg)}）`)
  // 默认主题应为 dark（html 含 dark 类）
  const hasDarkClass = await page.evaluate(() => document.documentElement.classList.contains('dark'))
  const hasLightClass = await page.evaluate(() => document.documentElement.classList.contains('light'))
  assert(hasDarkClass || !hasLightClass, '默认挂载为深色主题（dark 类存在或 light 类不存在）')

  console.log('[1.5] HUD 顶部无多余空白（logo 34px 锁定 / 品牌区横排 / HUD 高度收敛）')
  const logoH = await page.locator('.wf-logo').evaluate((el) => el.getBoundingClientRect().height)
  assert(logoH >= 30 && logoH <= 40, `logo 渲染高度锁定 34px（实际 ${logoH.toFixed(1)}px）`)
  const brandDisplay = await page.locator('.wf-brand').evaluate((el) => getComputedStyle(el).display)
  assert(brandDisplay === 'flex', `.wf-brand 为 flex 横排（实际 display=${brandDisplay}）`)
  const hudH = await page.locator('.wf-hud').evaluate((el) => el.getBoundingClientRect().height)
  assert(hudH <= 90, `HUD 高度收敛无多余空白（实际 ${hudH.toFixed(1)}px ≤ 90px）`)

  const cmdBtn = page.getByRole('button', { name: /口令对照表/ })
  const aliasBtn = page.getByRole('button', { name: /战甲外号对照表/ })
  await assert(await cmdBtn.isVisible(), '口令对照表 子页签按钮可见')
  await assert(await aliasBtn.isVisible(), '战甲外号对照表 子页签按钮可见')

  console.log('[2] 口令对照表：数据拉取 + 渲染（深色）')
  await cmdBtn.click()
  await page.waitForSelector('.wf-ref-table tbody tr', { timeout: 15000 })
  const cmdRows = await page.locator('.wf-ref-table tbody tr').count()
  assert(cmdRows === 35, `口令对照表渲染 35 行（实际 ${cmdRows}）`)
  const cmdCountText = await page.locator('.wf-ref-count').innerText()
  assert(cmdCountText.includes('35 条口令'), `计数文案正确：『${cmdCountText.trim()}』`)

  console.log('[3] 口令对照表：过滤交互（深色）')
  await page.locator('.wf-input').fill('奸商')
  await page.waitForTimeout(300)
  const filtered = await page.locator('.wf-ref-table tbody tr').count()
  assert(filtered >= 1 && filtered < 35, `过滤“奸商”后行数收敛为 ${filtered}`)
  await page.locator('.wf-input').fill('')
  await page.waitForTimeout(200)

  console.log('[4] 战甲外号对照表：数据拉取 + 渲染（深色）')
  await aliasBtn.click()
  await page.waitForSelector('.wf-alias-sec', { timeout: 15000 })
  await page.waitForSelector('.wf-alias-tag', { timeout: 15000 })
  const secCount = await page.locator('.wf-alias-sec').count()
  assert(secCount === 2, `外号表分 2 个分组（实际 ${secCount}）`)
  const aliasRows = await page.locator('.wf-alias-sec .wf-ref-table tbody tr').count()
  assert(aliasRows === EXPECTED_FRAMES, `外号表渲染 ${EXPECTED_FRAMES} 个战甲行（实际 ${aliasRows}）`)
  const tagCount = await page.locator('.wf-alias-tag').count()
  assert(tagCount >= EXPECTED_FRAMES, `外号标签渲染（共 ${tagCount} 个）> 战甲数`)
  const aliasCountText = await page.locator('.wf-ref-count').innerText()
  assert(aliasCountText.includes(`${EXPECTED_FRAMES} 条战甲`), `计数文案正确：『${aliasCountText.trim()}』`)
  await shot('wf_aliases')

  console.log('[5] 战甲外号对照表：过滤交互（深色）')
  await page.locator('.wf-input').fill('咖喱棒')
  await page.waitForTimeout(300)
  const aliasFilteredTags = await page.locator('.wf-alias-tag').count()
  assert(aliasFilteredTags >= 1, `过滤“咖喱棒”后仍有命中（${aliasFilteredTags} 个标签）`)
  await page.locator('.wf-input').fill('')
  await page.waitForTimeout(200)

  // 锁定「查漏补缺」新增战甲：蘑菇甲（Nokko）/ 水墨甲（Follie）必须可命中
  await page.locator('.wf-input').fill('蘑菇甲')
  await page.waitForTimeout(300)
  const hitNokko = await page.locator('.wf-alias-tag').count()
  assert(hitNokko >= 1, `过滤“蘑菇甲”（新增 Nokko）后仍有命中（${hitNokko} 个标签）`)
  await page.locator('.wf-input').fill('水墨甲')
  await page.waitForTimeout(300)
  const hitFollie = await page.locator('.wf-alias-tag').count()
  assert(hitFollie >= 1, `过滤“水墨甲”（新增 Follie）后仍有命中（${hitFollie} 个标签）`)
  await page.locator('.wf-input').fill('')
  await page.waitForTimeout(200)

  console.log('[6] 切换到浅色主题并验证自适应')
  await page.evaluate(() => localStorage.setItem('wn_settings', JSON.stringify({ theme: 'light' })))
  await page.reload({ waitUntil: 'domcontentloaded' })
  const wfTab2 = page.getByRole('button', { name: /Warframe/ }).first()
  await wfTab2.waitFor({ state: 'visible', timeout: 20000 })
  await wfTab2.click()
  await page.waitForSelector('.wf-admin', { timeout: 15000 })
  await page.waitForTimeout(700)
  const lightBg = await page.locator('.wf-admin').evaluate((el) => getComputedStyle(el).backgroundColor)
  assert(brightness(lightBg) > 200, `浅色主题 .wf-admin 背景为浅色（亮度 ${brightness(lightBg)}）`)
  // 浅色主题下文字应为深色（而非白）
  const lightText = await page.locator('.wf-title').evaluate((el) => getComputedStyle(el).color)
  assert(brightness(lightText) < 120, `浅色主题下标题文字为深色（亮度 ${brightness(lightText)}）`)
  const lightActiveBtnBg = await page.locator('.wf-subtabs button.active').evaluate((el) => getComputedStyle(el).backgroundColor)
  assert(brightness(lightActiveBtnBg) < 120, `浅色主题下激活子页签底色为深金（亮度 ${brightness(lightActiveBtnBg)}）`)
  await shot('wf_light_commands')

  // 浅色主题功能不受损：子页签 + 数据仍渲染
  const cmdBtnL = page.getByRole('button', { name: /口令对照表/ })
  const aliasBtnL = page.getByRole('button', { name: /战甲外号对照表/ })
  await cmdBtnL.click()
  await page.waitForSelector('.wf-ref-table tbody tr', { timeout: 15000 })
  const cmdRowsL = await page.locator('.wf-ref-table tbody tr').count()
  assert(cmdRowsL === 35, `浅色主题：口令对照表仍渲染 35 行（实际 ${cmdRowsL}）`)
  await aliasBtnL.click()
  await page.waitForSelector('.wf-alias-sec', { timeout: 15000 })
  const aliasRowsL = await page.locator('.wf-alias-sec .wf-ref-table tbody tr').count()
  assert(aliasRowsL === EXPECTED_FRAMES, `浅色主题：外号表仍渲染 ${EXPECTED_FRAMES} 行（实际 ${aliasRowsL}）`)
  await shot('wf_light_aliases')

  console.log('[7] 控制台 / 页面错误检查')
  assert(pageErrors.length === 0, `无未捕获页面异常（${pageErrors.length}）`)
  const realConsoleErrs = consoleErrors.filter(e => !/favicon|net::ERR|Failed to load resource/i.test(e))
  assert(realConsoleErrs.length === 0, `无功能性 console.error（${realConsoleErrs.length}）`)

  console.log('\nACCEPTANCE_PASS ✅')
  await browser.close()
  process.exit(0)
} catch (e) {
  console.error('\nACCEPTANCE_FAIL ❌', e.message)
  try { await shot('wf_reference_error') } catch (_) {}
  await browser.close()
  process.exit(1)
}

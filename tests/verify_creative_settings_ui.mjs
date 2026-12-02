// 验证创意工坊 UI 重构（2026-09-10）：
//   1) 模型下拉从底部「创作设置」提到顶部工具栏独立放置（.su-model.top 可见）
//   2) 创作设置（流式/角色/测试对话）改为「⚙️ 创作设置」弹窗，点开可见
//   3) 底部 .wb-setup 块已移除（不再臃肿）
// 机器判定：node 运行，assert 抛错 → 非零退出；成功打印 CREATIVE_SETTINGS_UI_OK。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const errors = []
function assert(cond, msg) { if (!cond) throw new Error('ASSERT FAIL: ' + msg) }

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage()
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push(String(e)))

try {
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle', timeout: 30000 })
  // 顶部工具栏渲染（创意工坊三栏布局）
  await page.waitForSelector('.workbench', { timeout: 15000 })
  await page.waitForSelector('.wb-top', { timeout: 15000 })

  // ① 模型下拉独立放在顶部工具栏
  const topModel = page.locator('.wb-top .su-model.top')
  await topModel.first().waitFor({ state: 'visible', timeout: 10000 })
  assert(await topModel.count() >= 1, '顶部应存在独立的模型下拉(.su-model.top)')

  // ② ⚙️ 创作设置按钮在顶部
  const settingsBtn = page.locator('.chat-toolbar button:has-text("创作设置")')
  await settingsBtn.waitFor({ state: 'visible', timeout: 10000 })
  assert(await settingsBtn.count() >= 1, '顶部应存在「⚙️ 创作设置」按钮')

  // 点击打开弹窗
  await settingsBtn.first().click()
  const dlg = page.locator('.creative-setup-dialog')
  await dlg.waitFor({ state: 'visible', timeout: 10000 })
  const dlgText = await dlg.innerText()
  assert(dlgText.includes('流式传输'), '创作设置弹窗应包含「流式传输」开关')
  assert(dlgText.includes('角色'), '创作设置弹窗应包含「角色」入口')
  assert(dlgText.includes('测试对话'), '创作设置弹窗应包含「测试对话」入口')
  // 弹窗内不应再放模型下拉（模型已提到顶部独立）
  const dlgModel = dlg.locator('.su-model')
  assert(await dlgModel.count() === 0, '创作设置弹窗内不应再含模型下拉（已提到顶部）')

  // ③ 底部 .wb-setup 块已移除
  const wbSetup = page.locator('.wb-setup')
  assert(await wbSetup.count() === 0, '底部「创作设置」块(.wb-setup)应已移除')

  // 关闭弹窗（点遮罩）避免影响后续
  await page.mouse.click(5, 5)
  console.log('CREATIVE_SETTINGS_UI_OK')
} catch (e) {
  console.error('CREATIVE_SETTINGS_UI_FAIL:', e.message)
  if (errors.length) console.error('页面错误:', errors.slice(0, 5).join(' | '))
  process.exitCode = 1
} finally {
  await browser.close()
}

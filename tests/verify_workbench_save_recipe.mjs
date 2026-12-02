// 验证「创作工作台」(Workbench.vue，/creative 默认 tab) 的「💾 存为配方」入口已正确挂载且可点击。
//
// 背景（2026-09-10 真实 bug，用户第三次反馈才定位对页面）：
//   用户点的「存为配方」在内嵌的 Workbench（/creative 默认 tab），不是创意工坊其他 tab。
//   旧 saveAsRecipe 两处缺陷：①守卫 !currentSid||!output 时静默 return 无提示；
//   ②成功时调 confirm.ok（useConfirm.ok 仅关闭弹窗、不渲染），所以保存成功也看不到"已存为配方"。
//   本次修复：守卫仅校验 output 且失败给 alertError；成功改 confirm.alertInfo（可见）。
//
// 说明：完整"保存"链路需要工作台先在线生成一次产出（output 才非空），离线 harness 无法触发 LLM 生成，
//       故本测试只验证入口按钮挂载/可点击（烟雾测试），保存逻辑由代码审查 + 构建 + 后端路由存在性保证。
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
  const pageErrors = []
  page.on('pageerror', (e) => pageErrors.push(String(e)))
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  await wait(1500)

  // 默认 tab 即「创作工作台」，应挂载 Workbench
  const wbMounted = await page.locator('.workbench-pane .workbench').count()
  assert(wbMounted >= 1, 'Workbench（创作工作台）未挂载')

  // 「💾 存为配方」按钮应可见（用户点击的入口）
  const saveBtn = page.locator('.workbench button:has-text("存为配方")')
  assert((await saveBtn.count()) >= 1, 'Workbench 内「💾 存为配方」按钮未找到')
  await saveBtn.first().click()
  await wait(300)
  log('[OK] 1) 「💾 存为配方」入口按钮已挂载且可点击，无 JS 报错')

  assert(pageErrors.length === 0, '点击过程中发生 JS 报错：' + pageErrors.join('; '))
  log('[OK] 2) 点击过程无未捕获 JS 错误')

  log('=== ALL PASS: WORKBENCH_SAVE_RECIPE_ENTRY_OK ===')
} catch (e) {
  console.error('FAIL:', e.message)
  errors.push(e.message)
  if (page) {
    try { await page.screenshot({ path: 'logs/_e2e_workbench_save_recipe_fail.png', fullPage: true }) } catch (_) {}
  }
  process.exitCode = 1
} finally {
  if (browser) await browser.close()
  if (errors.length) {
    console.error('Errors:', errors)
    process.exit(1)
  }
}

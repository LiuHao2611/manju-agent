// 验证：QQ 任务中心「生图计划」的模板下拉可用（2026-09-13）
// ---------------------------------------------------------------------------
// 背景（缺陷复盘）：文生图计划此前**没有模板入口**（只有放大计划有），
// 修完后下拉仍为空 —— 真因是加载模板的 watch 未加 immediate，而页面初始值
// 就是「生图计划 + 本地 ComfyUI」，watch 不触发 → 永远不调接口。
//
// 判定方式：真实 UI 断言（Playwright 打开 8099），任何失败 exit 1。
//   1. 默认（生图计划 + 本地 ComfyUI）下即加载模板列表，无需任何切换
//   2. 下拉除「默认」外至少有一个真实模板（tpl_ 前缀）
//   3. 选中模板后 v-model 生效（select.value 跟随）
//   4. 不应出现「未取到可用文生图模板」空态提示
// 运行：cd D:/AI/manju_agent && node tests/verify_qq_t2i_plan_template.mjs
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
let passed = 0
function assert(cond, msg) {
  if (!cond) throw new Error('ASSERT FAIL: ' + msg)
  passed++
  console.log('  ok:', msg)
}

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPCache: true })
const page = await ctx.newPage()

try {
  console.log('[1] 打开 QQ 机器人管理页 → 任务中心')
  await page.goto(BASE + '/qq-bridge', { waitUntil: 'domcontentloaded' })
  // 等 SPA 渲染出页签（tab 文案带 emoji 前缀：📋 任务中心）
  await page.waitForSelector('.qq-tabs', { timeout: 20000 })
  await page.getByRole('button', { name: /任务中心/ }).first().click()

  console.log('[2] 默认态（生图计划 + 本地 ComfyUI）下模板下拉应已加载')
  const sel = page.locator('select.qq-input').filter({ hasText: '模板：默认' }).first()
  await sel.waitFor({ state: 'visible', timeout: 20000 })

  // 等选项真正被填充（接口异步返回）
  await page.waitForFunction(
    () => {
      const s = [...document.querySelectorAll('select.qq-input')]
        .find((x) => [...x.options].some((o) => o.textContent.includes('模板：默认')))
      return !!s && s.options.length > 1
    },
    null,
    { timeout: 20000 },
  )

  const opts = await sel.locator('option').evaluateAll((els) =>
    els.map((e) => ({ value: e.value, text: (e.textContent || '').trim() })),
  )
  assert(opts.length > 1, `下拉存在真实模板（选项数 ${opts.length} > 1）`)

  const real = opts.filter((o) => o.value && o.value.startsWith('tpl_'))
  assert(real.length >= 1, `存在 tpl_ 前缀的真实模板（${real.map((o) => o.text).join('、')}）`)

  console.log('[3] 选中模板后 v-model 生效')
  await sel.selectOption(real[0].value)
  const v = await sel.inputValue()
  assert(v === real[0].value, `选中的模板值已写入 v-model（${v}）`)

  console.log('[4] 不应出现空态提示')
  const emptyTip = await page.locator('.tc-tpl-empty').count()
  assert(emptyTip === 0, '未出现「未取到可用文生图模板」')

  console.log(`\nT2I_PLAN_TEMPLATE_OK — ${passed} 项断言全部通过`)
} catch (e) {
  console.error('\nT2I_PLAN_TEMPLATE_FAIL —', e.message)
  process.exitCode = 1
} finally {
  await browser.close()
}

// 「跳过剩余提取 → 资产运营（一键生成参考图）」前端交互验证（2026-09-18）
// 用户诉求：仅提取需要的资产后，允许跳过资产提取阶段，直接进入一键生成资产参考图。
// 验证点：
//  ① extract 阶段存在 pending 项 + 已创建资产时，「跳过剩余 → 一键生成参考图」按钮可见；
//  ② 点击 → 自研确认弹窗 → 确认后，阶段切换到「资产运营」，右侧参考图生成面板可见；
//  ③ 刷新后仍停留在资产运营（跳过已持久化，不再要求提取剩余项）。
// 运行前提：前端 8099 + 后端 7788 已启动；项目 4636d5b7 当前处于提取阶段且有待提取项。
// 用法：node tests/verify_skip_extract_to_ops.mjs
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const PID = '4636d5b7-5ed0-428c-b3f7-d623d69c6ab2'
const URL = `${BASE}/projects/${PID}/assets`

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPSErrors: true })
const page = await ctx.newPage()
const fail = (msg) => { console.log('FAIL:', msg); process.exitCode = 1 }

try {
  await page.goto(URL, { waitUntil: 'networkidle' })
  await page.waitForTimeout(1200)

  // 1) 断言处于提取阶段且跳过按钮可见
  const btn = page.locator('button', { hasText: '跳过剩余' }).first()
  const btnVisible = await btn.isVisible().catch(() => false)
  console.log('skip-remaining button visible:', btnVisible)
  if (!btnVisible) {
    // 也许已在 ops（例如先前已跳过）——仍检查参考图面板
    const opsSummary = await page.locator('.ops-summary').count()
    const refPanel = await page.locator('.ref-queue-panel').count()
    console.log('already in ops? ops-summary=', opsSummary, 'ref-panel=', refPanel)
    if (!refPanel) fail('未处于提取阶段且无参考图面板，无法验证')
    await page.screenshot({ path: 'D:/AI/manju_agent/.tmp/skip_extract_ops.png' })
    console.log('SKIP_ALREADY_OPS')
  } else {
    const btnText = await btn.innerText()
    console.log('button text:', btnText.replace(/\s+/g, ' ').trim())

    // 2) 点击 → 确认弹窗 → 确认
    await btn.click()
    const cd = page.locator('.cd-box')
    await cd.waitFor({ state: 'visible', timeout: 5000 })
    const msg = await cd.innerText()
    console.log('confirm dialog:', msg.slice(0, 120).replace(/\n/g, ' '))
    await cd.locator('button', { hasText: /确定|确认|跳过/ }).first().click()

    // 3) 等待阶段切到资产运营：参考图面板出现
    await page.locator('.ref-queue-panel').waitFor({ state: 'visible', timeout: 10000 })
    console.log('ref-queue-panel visible after skip: true')
    const stepTexts = await page.locator('.stage-step .st-label').allInnerTexts()
    console.log('stages:', stepTexts.join(' → '))
    const opsActive = await page.locator('.stage-step.st-active .st-label', { hasText: '资产运营' }).count()
    console.log('ops stage active:', opsActive > 0)
    if (!opsActive) fail('资产运营阶段未激活')

    // 4) 刷新后仍停留在资产运营（跳过已持久化）
    await page.reload({ waitUntil: 'networkidle' })
    await page.waitForTimeout(1200)
    const refPanel2 = await page.locator('.ref-queue-panel').count()
    const skipBtn2 = await page.locator('button', { hasText: '跳过剩余' }).count()
    console.log('after reload: ref-panel=', refPanel2, 'skip-btn=', skipBtn2)
    if (!refPanel2) fail('刷新后参考图面板不可见')
    if (skipBtn2 > 0) fail('刷新后仍显示跳过按钮（未持久化）')

    await page.screenshot({ path: 'D:/AI/manju_agent/.tmp/skip_extract_ops.png' })
    console.log('screenshot saved')
  }
} catch (e) {
  fail('exception: ' + (e && e.message ? e.message : e))
}

await browser.close()
if (process.exitCode) {
  console.log('SKIP_EXTRACT_VERIFY_FAIL')
} else {
  console.log('SKIP_EXTRACT_VERIFY_OK')
}

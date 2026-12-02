// 沙雕动画模块 · E2E-3 制作向导 + 发布中心 + 设置（设计文档 §3.4/§3.5/§3.6）
// 用法：node tests/verify_shadiao_guide.mjs
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const URL = `${BASE}/shadiao`
const SHOT_DIR = 'D:/AI/manju_agent/.tmp'

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPSErrors: true })
const page = await ctx.newPage()
const fail = (msg) => { console.log('FAIL:', msg); process.exitCode = 1 }
let passed = 0

async function ok(label, cond) {
  console.log((cond ? 'PASS' : 'FAIL') + ':', label)
  if (cond) passed++
  else fail(label)
}

try {
  await page.goto(URL, { waitUntil: 'networkidle' })
  await page.waitForTimeout(1000)

  // ===== 制作向导 =====
  await page.locator('.sd-tabs .el-tabs__item', { hasText: '制作向导' }).click()
  await page.waitForTimeout(600)
  const stepTabs = await page.locator('.sd-step-tab').count()
  console.log('guide step tabs:', stepTabs)
  ok('8 guide steps', stepTabs === 8)
  ok('redline banner visible', await page.locator('.sd-redline').isVisible())

  // 步骤4：三手法 + 景别映射 + 六路线对比
  await page.locator('.sd-step-tab', { hasText: '动画动效' }).click()
  await page.waitForTimeout(500)
  const mainTxt = await page.locator('.sd-guide-main').innerText()
  const bodyTxt = await page.locator('.sd-guide').innerText()
  console.log('step4 tables count:', await page.locator('.sd-tbl').count())
  ok('step4 shows 三手法 table', mainTxt.includes('部位动效三手法') && mainTxt.includes('剪映') && mainTxt.includes('骨骼动画') && mainTxt.includes('逐帧'))
  ok('step4 shows 景别映射 table', mainTxt.includes('景别 ↔ 初始缩放') && mainTxt.includes('大特写'))
  ok('six-route table on page', bodyTxt.includes('动效六路线对比'))

  // 步骤2 命令块
  await page.locator('.sd-step-tab', { hasText: '配音' }).click()
  await page.waitForTimeout(400)
  const cmdCount = await page.locator('.sd-cmd').count()
  console.log('voice step command blocks:', cmdCount)
  ok('command blocks present', cmdCount >= 1)

  // 完成勾选（当前激活=配音步骤）：进度文本 1 / 8
  const progress0 = await page.locator('.sd-guide-head span').first().innerText()
  await page.locator('.sd-step-done').first().click()
  await page.waitForTimeout(400)
  const progress1 = await page.locator('.sd-guide-head span').first().innerText()
  console.log('progress:', progress0.trim(), '->', progress1.trim())
  ok('step done toggle updates progress', /1 \/ 8/.test(progress1))

  // 刷新 → 切配音步 → 完成态持久化
  await page.reload({ waitUntil: 'networkidle' })
  await page.waitForTimeout(1200)
  await page.locator('.sd-tabs .el-tabs__item', { hasText: '制作向导' }).click()
  await page.waitForTimeout(600)
  await page.locator('.sd-step-tab', { hasText: '配音' }).click()
  await page.waitForTimeout(400)
  const doneTxt = await page.locator('.sd-step-done').first().innerText()
  const progress2 = await page.locator('.sd-guide-head span').first().innerText()
  console.log('after reload:', doneTxt.trim(), progress2.trim())
  ok('step done persisted after reload', doneTxt.includes('已完成') && /1 \/ 8/.test(progress2))
  // 复原
  await page.locator('.sd-step-done').first().click()
  await page.waitForTimeout(300)

  await page.screenshot({ path: `${SHOT_DIR}/shadiao_guide_dark.png` })
  console.log('screenshot: shadiao_guide_dark.png')

  // ===== 发布中心 =====
  await page.locator('.sd-tabs .el-tabs__item', { hasText: '发布中心' }).click()
  await page.waitForTimeout(600)
  const platRows = await page.locator('.sd-pub-grid .sd-tbl tbody tr').count()
  console.log('platform rows:', platRows)
  ok('5 platforms in spec table', platRows === 5)
  const cliCount = await page.locator('.sd-cli').count()
  console.log('checklist items:', cliCount)
  ok('8 checklist items', cliCount === 8)
  await page.locator('.sd-cli input').first().check()
  await page.waitForTimeout(200)
  await page.reload({ waitUntil: 'networkidle' })
  await page.waitForTimeout(1200)
  await page.locator('.sd-tabs .el-tabs__item', { hasText: '发布中心' }).click()
  await page.waitForTimeout(600)
  const checked = await page.locator('.sd-cli input').first().isChecked()
  ok('checklist persisted after reload', checked)
  await page.locator('.sd-cli input').first().uncheck()
  await page.waitForTimeout(200)

  await page.screenshot({ path: `${SHOT_DIR}/shadiao_publish_dark.png` })
  console.log('screenshot: shadiao_publish_dark.png')

  // ===== 设置 =====
  await page.locator('.sd-tabs .el-tabs__item', { hasText: '设置' }).click()
  await page.waitForTimeout(600)
  const setText = await page.locator('.sd-settings').innerText()
  ok('settings shows voice list', setText.includes('配音音色速查') && setText.includes('晓晓'))
  ok('settings shows data management', setText.includes('导出全部本地数据') && setText.includes('清空本地数据'))
  const voiceOpts = await page.locator('.sd-voice').count()
  console.log('voice options shown:', voiceOpts)
  ok('voice options >= 10', voiceOpts >= 10)

  await page.screenshot({ path: `${SHOT_DIR}/shadiao_settings_dark.png` })
  console.log('screenshot: shadiao_settings_dark.png')
  console.log(`\nRESULT: ${passed} PASS`)
} catch (e) {
  console.log('EXCEPTION:', e.message)
  await page.screenshot({ path: `${SHOT_DIR}/shadiao_guide_err.png` }).catch(() => {})
  process.exitCode = 1
} finally {
  await browser.close()
}

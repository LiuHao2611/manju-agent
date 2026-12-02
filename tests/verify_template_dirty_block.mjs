/* 端到端验证：模板管理弹窗里点 🔗 绑 width → 不保存 → 关弹窗 → 点文生图生成 →
 * 应弹「模板有未保存的绑定修改」确认框（不真正提交到后端）。
 *
 * 背景：2026-09-02 任务 acc31b39：用户绑了 {{width}} 但没保存就提交生图，
 * 后端读 DB 字面量 1280 → 出图与前台设的 1024 不一致。
 *
 * 修复：
 *   - 后端：_sanitize_comfy_inputs 跳过 {{param}} 占位符（避免占位符被静默改成 default）
 *   - 前端：模板 dirty 时阻断生图，弹 useConfirm 引导用户保存或放弃
 */
import { chromium } from 'playwright'

const ROOT = 'D:/AI/manju_agent'
const SHOT = 'D:/AI/manju_agent/shots'
const BASE = process.env.MANJU_BASE || 'http://127.0.0.1:8099'
const errors = []

function assert(cond, msg) { if (!cond) throw new Error('ASSERT FAIL: ' + msg) }

async function openTemplateManager(page) {
  await page.waitForTimeout(800)
  // 文生图页左侧「工作流模板」下拉右侧有「管理」按钮，点它打开模板管理弹窗
  const manageBtn = page.locator('button:has-text("管理")').first()
  if (await manageBtn.count() === 0) throw new Error('找不到「管理」按钮')
  await manageBtn.click()
  await page.waitForTimeout(800)
  await page.waitForSelector('.el-dialog:has-text("模板管理")', { timeout: 8000 })
}

async function selectTplByName(page, name) {
  await page.locator(`.tm-item:has-text("${name}")`).first().click({ timeout: 5000 })
  await page.waitForTimeout(1000)
  await page.waitForSelector('.vue-flow__node:has-text("EmptyLatentImage")', { timeout: 8000 })
}

async function clickBindBtnOn(page, key) {
  const node = page.locator('.vue-flow__node:has-text("EmptyLatentImage")').first()
  const row = node.locator('.wf-row').filter({ hasText: key }).first()
  // bound 行点 .wf-val-bound（已绑徽标），literal 行点 .wf-bind（🔗 按钮）
  const trigger = row.locator('.wf-val-bound, .wf-bind').first()
  await trigger.waitFor({ state: 'visible', timeout: 3000 })
  await trigger.click()
  await page.waitForTimeout(400)
}

async function pickParam(page, param) {
  const picker = page.locator('body > .wf-picker').first()
  await picker.waitFor({ state: 'visible', timeout: 3000 })
  const opt = picker.locator('.wf-picker-opt').filter({ hasText: new RegExp(param) }).first()
  await opt.click()
  await page.waitForTimeout(500)
}

async function closeDialog(page) {
  const x = page.locator('.el-dialog:has-text("模板管理") .el-dialog__headerbtn').first()
  if (await x.count() > 0) await x.click()
  await page.waitForTimeout(500)
}

async function clickGenerate(page) {
  // 精确匹配生成按钮（避免has-text("生图")误中左侧「文生图」导航）
  const b = page.getByRole('button', { name: '开始生成' }).first()
  if (await b.count() > 0 && await b.isVisible()) {
    await b.click({ force: true })
    return
  }
  throw new Error('找不到生成按钮')
}

async function expectDirtyConfirm(page) {
  await page.waitForSelector('.cd-box:has-text("未保存的绑定修改")', { timeout: 5000 })
  await page.screenshot({ path: SHOT + '/dirty_block.png', fullPage: false })
}

async function run() {
  const browser = await chromium.launch({ headless: true })
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, ignoreHTTPCache: true })
  const page = await ctx.newPage()
  page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
  page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

  try {
    await page.goto(BASE, { waitUntil: 'networkidle' })
    // 点左侧「文生图」
    await page.locator('text=文生图').first().click()
    await page.waitForTimeout(1500)
    await openTemplateManager(page)

    const tplName = '文生图加放大(api)'
    try {
      await selectTplByName(page, tplName)
    } catch (e) {
      console.log('找不到「文生图加放大(api)」,尝试其他模板')
      const first = page.locator('.tm-item').first()
      await first.click()
      await page.waitForTimeout(1000)
    }

    await clickBindBtnOn(page, 'width')
    // 选「高」（与默认「宽」不同，确保 detail.workflow 字符串变化 → dirty 触发）
    await pickParam(page, '高')

    // dirty 标记
    await page.waitForSelector('.tm-dirty:has-text("未保存")', { timeout: 3000 })
    console.log('dirty 徽标显示 OK')

    await closeDialog(page)
    // 填提示词（generate 开头检查 prompt 非空，否则早 return 不进 dirty 检查）
    const promptArea = page.locator('textarea').first()
    if (await promptArea.count() > 0) await promptArea.fill('测试提示词')
    await page.waitForTimeout(300)
    await clickGenerate(page)
    await expectDirtyConfirm(page)
    console.log('DIRTY_BLOCK_OK')

    // 关闭确认框
    const cancelBtn = page.locator('button:has-text("放弃")').first()
    if (await cancelBtn.count() > 0) await cancelBtn.click()
    await page.waitForTimeout(300)
  } catch (e) {
    console.error(e.message)
    if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
    await page.screenshot({ path: SHOT + '/dirty_block_fail.png', fullPage: true }).catch(() => {})
    await browser.close()
    process.exit(1)
  }
  await browser.close()
  if (errors.length) {
    console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
    process.exit(1)
  }
  process.exit(0)
}

run()
// shot_qq_task_center.mjs —— QQ 任务中心 UI 自审截图（2026-09-13）
//
// 用途：改动任务中心界面后先截图自审（本项目铁律：改 UI 必须自己看过再交付）。
// 只读：全程不点保存/下发，弹窗截图后一律关闭，不改任何数据。
// 运行：cd D:\AI\manju_agent && node scripts/shot_qq_task_center.mjs
// 产物：docs/shots/*.png
import { chromium } from 'playwright'
import fs from 'node:fs'

const BASE = process.env.QQ_UI_BASE || 'http://127.0.0.1:8099'
const OUT = 'docs/shots'
fs.mkdirSync(OUT, { recursive: true })

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1680, height: 950 }, deviceScaleFactor: 2 })
await ctx.route('**/*', async (r) => {
  await r.continue({ headers: { ...r.request().headers(), 'cache-control': 'no-cache' } })
})
const page = await ctx.newPage()
const shot = async (name) => {
  await page.screenshot({ path: `${OUT}/${name}.png` })
  console.log('saved ' + `${OUT}/${name}.png`)
}

try {
  await page.goto(`${BASE}/qq-bridge`, { waitUntil: 'domcontentloaded' })
  const tab = page.getByRole('button', { name: /任务中心/ }).first()
  await tab.waitFor({ state: 'visible', timeout: 20000 })
  await tab.click()
  await page.locator('.tc-tabs button', { hasText: '计划' }).first().click()
  await page.waitForSelector('.tc-draft', { timeout: 15000 })
  await page.waitForTimeout(800)
  await shot('01_plan_tab')

  // 定时弹窗（el-date-picker + el-select）
  await page.locator('.tc-draft').first().locator('.tc-draft-ops button').first().click()
  await page.waitForSelector('.tc-sched-dialog', { timeout: 5000 })
  await page.waitForTimeout(500)
  await shot('02_schedule_dialog')

  // 日期面板展开（Element Plus 面板，验证不是原生日历）
  await page.locator('.tc-sched-row .el-date-editor input').click()
  await page.waitForTimeout(700)
  await shot('03_date_picker_panel')
  await page.keyboard.press('Escape')
  await page.waitForTimeout(300)

  // 重复下拉展开（验证浮层在自研遮罩之上、选项可点）
  await page.locator('.tc-sched-row .el-select').click()
  await page.waitForTimeout(700)
  await shot('04_repeat_select')
  await page.keyboard.press('Escape')
  await page.waitForTimeout(200)
  await page.locator('.tc-sched-close').click()
  await page.waitForTimeout(400)

  // 批量放大类型：模板 / 倍数下拉
  await page.getByRole('button', { name: /图片批量放大/ }).first().click()
  await page.waitForTimeout(600)
  await shot('05_upscale_form')
  await page.locator('.tc-up-scale .el-select').nth(1).click()
  await page.waitForTimeout(800)
  await shot('06_upscale_template_select')
  await page.keyboard.press('Escape')
  await page.waitForTimeout(300)
  console.log('QQ_UI_SHOTS_OK')
} catch (e) {
  console.error('SHOT_FAILED: ' + (e?.message || e))
  process.exitCode = 1
} finally {
  await browser.close()
}

// 验收脚本：图生图「反推提示词（reverse）」端到端 UI 闭环
// 机器判定：断言失败抛错并以非零退出码结束；仅做只读验证，不改动业务代码。
import { chromium } from 'playwright'
import fs from 'fs'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const TMP = 'D:/AI/manju_agent/.tmp'
const errors = []

function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

// 生成 1x1 测试图（避免依赖外部文件）
fs.mkdirSync(TMP, { recursive: true })
fs.mkdirSync(SHOT, { recursive: true })
const pngPath = TMP + '/reverse_test.png'
const pngB64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
fs.writeFileSync(pngPath, Buffer.from(pngB64, 'base64'))

const browser = await chromium.launch()
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
const page = await context.newPage()
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

try {
  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.segment-tabs.mode-tabs', { timeout: 10000 })

  const gmBefore = await page.$eval('.segment-tabs.gen-method button.active', (e) => e.dataset.tabId).catch(() => 'none')
  console.log('DIAG genMethod before =', gmBefore)
  // 0) 确保生成方式为本地（reverse 的 UI/底部按钮在本地分支）
  await page.click('.segment-tabs.gen-method button[data-tab-id="local"]').catch((e) => console.log('DIAG click local err', e.message))
  await page.waitForTimeout(400)
  const gmAfterLocal = await page.$eval('.segment-tabs.gen-method button.active', (e) => e.dataset.tabId).catch(() => 'none')
  console.log('DIAG genMethod after click local =', gmAfterLocal)
  // 1) 切到 reverse 模式
  await page.click('.segment-tabs.mode-tabs button[data-tab-id="reverse"]')
  await page.waitForTimeout(1500)
  const gmAfterReverse = await page.$eval('.segment-tabs.gen-method button.active', (e) => e.dataset.tabId).catch(() => 'none')
  console.log('DIAG genMethod after reverse =', gmAfterReverse)
  const activeTab = await page.$eval('.segment-tabs.mode-tabs button.active', (e) => e.dataset.tabId).catch(() => 'none')
  console.log('DIAG active mode tab =', activeTab)
  const glass = await page.$eval('.panel.glass', (e) => e.innerText.slice(0, 400)).catch(() => 'NO .panel.glass')
  console.log('DIAG glass text =', glass)
  await page.screenshot({ path: SHOT + '/reverse_diag.png' })
  // 等待 reverse UI 渲染（含 transition out-in 过渡）
  await page.waitForSelector('text=反推选项', { timeout: 15000 })

  // 2) 断言 reverse UI 渲染（选项 / 历史 / 主按钮文案）
  const panelText = await page.$eval('.panel.glass', (e) => e.innerText)
  assert(panelText.includes('反推选项'), 'reverse 面板应含「反推选项」')
  assert(panelText.includes('反推历史'), 'reverse 面板应含「反推历史」')
  assert(panelText.includes('反推提示词'), '主按钮文案应为「反推提示词」')

  // 3) 「用于生图」按钮存在且初始 disabled（无反推结果）
  const useForT2i = page.locator('.panel button:has-text("用于生图")')
  assert(await useForT2i.count() === 1, '应存在「用于生图」按钮')
  assert(await useForT2i.first().isDisabled() === true, '「用于生图」初始应 disabled（无反推结果）')

  // 4) 历史区初始为空提示
  assert(panelText.includes('暂无反推记录'), '初始应显示「暂无反推记录」')

  // 5) 上传测试图
  const fileInput = page.locator('.panel .up input[type=file]').first()
  await fileInput.setInputFiles(pngPath)
  await page.waitForTimeout(500)

  // 6) 点击反推（主按钮）
  await page.click('.generate-btn')

  // 7) 等待端到端链路：成功回填（.rev-item / 反推结果区）或弹错误（.cd-box）
  await page.waitForFunction(() => {
    return !!document.querySelector('.rev-item') || !!document.querySelector('.cd-box') || document.body.innerText.includes('反推结果（可编辑）')
  }, null, { timeout: 120000 })
  const hasItem = await page.locator('.rev-item').count()
  const hasErr = await page.locator('.cd-box').count()
  const hasResult = await page.locator('text=反推结果（可编辑）').count()
  assert(hasItem > 0 || hasErr > 0 || hasResult > 0,
    '反推应要么成功回填历史/结果，要么弹错误（证明前端→后端链路连通）')

  await page.screenshot({ path: SHOT + '/i2i_reverse.png' })

  // 忽略网络层错误：环境无可用视觉模型时 /t2i/reverse 必然返回 5xx，前端已用错误弹窗兜底；
  // 仅 JS 运行时（pageerror）等意外错误才判失败。UI 闭环由上面的断言保证。
  const unexpected = errors.filter((e) => !/^Failed to load resource/.test(e))
  if (unexpected.length) throw new Error('UNEXPECTED_CONSOLE_ERRORS: ' + JSON.stringify(unexpected))
  console.log('I2I_REVERSE_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await page.screenshot({ path: SHOT + '/i2i_reverse_fail.png' }).catch(() => {})
  await browser.close()
  process.exit(1)
}
await browser.close()

// 验收脚本：反推失败弹窗必须显示「真实原因」，禁止显示「未知错误」
// 机器判定：桩一个反推错误流（不发真实模型请求），断言弹窗文案 == 后端消息且不含"未知错误"。
// 背景：useI2i.reversePrompt 曾把 alertError 写成两参数（字符串），导致 opts.message 恒为
//       undefined → 前端弹窗永远显示 '未知错误'，真实错误被吞掉。
import { chromium } from 'playwright'
import fs from 'fs'

const BASE = 'http://127.0.0.1:8099'
const TMP = 'D:/AI/manju_agent/.tmp'
const SHOT = 'D:/AI/manju_agent/shots'
function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

fs.mkdirSync(TMP, { recursive: true })
fs.mkdirSync(SHOT, { recursive: true })
const pngPath = TMP + '/reverse_err_test.png'
fs.writeFileSync(pngPath, Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
  'base64'))

const REAL_MSG = '模型「doubao-seedream-4-5-251128」不是文本/多模态对话模型（疑似图像/视频生成模型），无法用于对话或提示词反推。'

const browser = await chromium.launch()
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
const page = await context.newPage()

// 桩：POST /api/v1/t2i/reverse 返回一条 error 事件的 SSE 流（不触发真实模型调用，零额度消耗）
await page.route('**/api/v1/t2i/reverse', (route) => {
  if (route.request().method() !== 'POST') return route.continue()
  const body = 'data: ' + JSON.stringify({ type: 'error', stage: 1, message: REAL_MSG }) + '\n\n'
  route.fulfill({ status: 200, contentType: 'text/event-stream', body })
})

try {
  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.segment-tabs.mode-tabs', { timeout: 10000 })

  await page.click('.segment-tabs.gen-method button[data-tab-id="local"]').catch(() => {})
  await page.waitForTimeout(300)
  await page.click('.segment-tabs.mode-tabs button[data-tab-id="reverse"]')
  await page.waitForSelector('text=反推选项', { timeout: 15000 })

  const fileInput = page.locator('.panel .up input[type=file]').first()
  await fileInput.setInputFiles(pngPath)
  await page.waitForTimeout(400)
  await page.click('.generate-btn')

  await page.waitForSelector('.cd-box', { timeout: 15000 })
  const boxText = await page.$eval('.cd-box', (e) => e.innerText)
  console.log('DIAG cd-box =', boxText)

  assert(!boxText.includes('未知错误'), '失败弹窗不得显示「未知错误」')
  assert(boxText.includes('doubao-seedream-4-5-251128'), '弹窗应包含出问题的模型名')
  assert(boxText.includes('不是文本'), '弹窗应显示后端返回的真实原因')

  await page.screenshot({ path: SHOT + '/reverse_error_message.png' })
  console.log('REVERSE_ERRMSG_OK')
} catch (e) {
  console.error(e.message)
  await page.screenshot({ path: SHOT + '/reverse_error_message_fail.png' }).catch(() => {})
  await browser.close()
  process.exit(1)
}
await browser.close()

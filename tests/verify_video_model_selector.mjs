// 验证 ProjectFragmentEditor 生成模型选择器整合与在线模型列表获取
import { chromium } from 'playwright'
import path from 'path'
import fs from 'fs'

const BASE = 'http://localhost:8099'
const TMP = 'D:/AI/manju_agent/.tmp'
const SHOT = path.join(TMP, 'verify_video_model')
fs.mkdirSync(SHOT, { recursive: true })

const consoleErrors = []
const pageErrors = []
const networkRequests = []

const userDataDir = path.join(TMP, `pw_verify_vm_${Date.now()}_${process.pid}`)
fs.mkdirSync(userDataDir, { recursive: true })

const browser = await chromium.launch({
  headless: true,
  env: {
    ...process.env,
    PLAYWRIGHT_BROWSERS_PATH: 'C:/Users/L/AppData/Local/ms-playwright',
    TMPDIR: TMP, TEMP: TMP, TMP: TMP,
  },
})
const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } })
const page = await ctx.newPage()
page.on('console', m => {
  if (m.type() === 'error') consoleErrors.push(m.text())
  log('console', m.type(), m.text())
})
page.on('pageerror', e => pageErrors.push(String(e)))
page.on('request', r => {
  if (r.url().includes('/api/v1/')) {
    networkRequests.push({ method: r.method(), url: r.url() })
    log('request', r.method(), r.url())
  }
})

const log = (...a) => console.log('[verify]', ...a)
const fails = []
function check(cond, name) { if (cond) log('PASS:', name); else { log('FAIL:', name); fails.push(name) } }

const PROJECT_ID = '368273ea-9340-47b9-b190-88b801f5f59f'

try {
  // 1. 打开项目分镜编排页
  await page.goto(`${BASE}/projects/${PROJECT_ID}/editor`, { waitUntil: 'networkidle', timeout: 30000 })
  // 等待页面加载完成（"加载中…"消失）
  await page.waitForFunction(() => !document.body.innerText.includes('加载中…'), { timeout: 10000 })
  await page.waitForTimeout(1000)
  await page.screenshot({ path: path.join(SHOT, '01_fragment.png'), fullPage: true })

  // 2. 确认"生成模型"下拉框存在（原"底层模型"+"生成引擎"已整合）
  const bodyText = await page.locator('body').innerText()
  log('body text snippet:', bodyText.slice(0, 500))
  const modelSelect = page.locator('div').filter({ hasText: '生成模型' }).filter({ has: page.locator('.el-select') }).locator('.el-select').first()
  log('modelSelect count:', await modelSelect.count())
  check(await modelSelect.count() === 1, '生成模型选择器存在')
  // 只检查独立的 label 元素不存在（提示文本中的"底层模型"不算）
  check(await page.locator('label:has-text("底层模型")').count() === 0, '旧"底层模型"label 已移除')
  check(await page.locator('label:has-text("生成引擎")').count() === 0, '旧"生成引擎"label 已移除')

  // 3. 点击下拉框查看选项
  await modelSelect.click()
  await page.waitForTimeout(800)
  await page.screenshot({ path: path.join(SHOT, '02_dropdown.png'), fullPage: true })

  // 4. 选项中应包含在线模型
  const options = await page.locator('.el-select-dropdown__list .el-select-dropdown__item').allInnerTexts()
  log('options:', options)
  check(options.some(o => o.includes('Seedance 2.0 Pro')), '下拉选项包含 Seedance 2.0 Pro')
  check(options.some(o => o.includes('本地 ComfyUI')), '下拉选项包含本地 ComfyUI')

  // 5. 选择 Seedance 2.0 Pro（通过 dispatchEvent 直接触发选项点击）
  await page.locator('.el-select-dropdown__list .el-select-dropdown__item', { hasText: 'Seedance 2.0 Pro' }).evaluate(el => {
    el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))
  })
  await page.waitForTimeout(500)
  await page.screenshot({ path: path.join(SHOT, '03_selected.png'), fullPage: true })

  // 6. 保存项目参数变更
  await page.locator('button:has-text("保存")').first().click()
  await page.waitForTimeout(800)

  // 7. 监听生成视频请求
  const generatePromise = page.waitForRequest(r => r.url().includes('/segments/') && r.url().includes('/generate'), { timeout: 10000 })
  // 点击第一个"生成视频"按钮
  await page.locator('button:has-text("生成视频")').first().click()
  const req = await generatePromise
  const postData = req.postDataJSON ? req.postDataJSON() : {}
  log('generate request body:', JSON.stringify(postData))
  const params = postData.params || postData
  check(params.engine === 'online', '生成请求 engine=online')
  check(params.model_id === 'seedance-2.0-pro', '生成请求 model_id=seedance-2.0-pro')

  await page.screenshot({ path: path.join(SHOT, '04_generate.png'), fullPage: true })

  if (fails.length) {
    log('FAILED:', fails.join(', '))
    process.exitCode = 1
  } else {
    log('ALL PASSED')
  }
} catch (e) {
  log('ERROR:', e.message)
  await page.screenshot({ path: path.join(SHOT, '99_error.png'), fullPage: true })
  process.exitCode = 1
} finally {
  await ctx.close()
  await browser.close()
}

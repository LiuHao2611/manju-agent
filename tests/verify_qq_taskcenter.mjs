import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const OUT = 'D:/AI/manju_agent/tests/qq_taskcenter_verify.png'

const consoleErrors = []
const pageErrors = []

const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
const page = await browser.newPage({ viewport: { width: 1440, height: 1600 } })
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()) })
page.on('pageerror', (e) => pageErrors.push(String(e)))

await page.goto(`${BASE}/qq-bridge`, { waitUntil: 'load', timeout: 30000 })

// 等待 QQBridgePanel 页签渲染
await page.waitForFunction(() => document.body.innerText.includes('任务中心'), { timeout: 20000 })

// 点击「任务中心」页签（含 📋 任务中心 按钮）
const tabBtn = page.locator('button', { hasText: '任务中心' }).first()
await tabBtn.click()

// 等待 QQTaskCenter 标题渲染
await page.waitForFunction(() => {
  const h = document.querySelector('h1.qtc-title')
  return h && h.textContent.includes('QQ 任务中心')
}, { timeout: 20000 })

// 等待主体结构（计划区/队列/详情）稳定
await page.waitForTimeout(1500)

const result = await page.evaluate(() => {
  const bodyText = document.body.innerText
  const q = (sel) => document.querySelector(sel)
  const qa = (attr) => {
    const els = [...document.querySelectorAll('button')]
    return els.find((e) => e.getAttribute('title') === attr) || null
  }
  const refreshBtn = qa('刷新')
  const startBtn = qa('开始执行计划')
  const saveBtn = qa('存为计划')
  const importBtn = [...document.querySelectorAll('button')].find((e) => e.textContent.includes('导入计划'))

  return {
    hasSubmitBlock: bodyText.includes('下发任务'),
    hasSubtitle: bodyText.includes('bridge 队列与平台生成任务的合并监控视图'),
    title: q('h1.qtc-title') ? q('h1.qtc-title').textContent : null,
    refreshBtn: refreshBtn ? { title: refreshBtn.getAttribute('title'), text: refreshBtn.textContent.trim() } : null,
    importBtn: importBtn ? { text: importBtn.textContent.trim() } : null,
    startBtn: startBtn ? { title: startBtn.getAttribute('title'), text: startBtn.textContent.trim() } : null,
    saveBtn: saveBtn ? { title: saveBtn.getAttribute('title'), text: saveBtn.textContent.trim() } : null,
  }
})

await page.screenshot({ path: OUT, fullPage: true })

await browser.close()

console.log(JSON.stringify({
  result,
  consoleErrors,
  pageErrors,
}, null, 2))

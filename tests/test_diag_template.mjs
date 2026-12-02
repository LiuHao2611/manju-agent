import { chromium } from 'playwright'
const BASE = 'http://127.0.0.1:8099'
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
page.on('console', (m) => console.log('CONSOLE', m.type(), m.text().slice(0, 200)))
page.on('pageerror', (e) => console.log('PAGEERR', e.message.slice(0, 200)))
await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
await page.waitForSelector('.segment-tabs.gen-method', { timeout: 10000 })
await page.waitForTimeout(1500)
const apiRes = await page.evaluate(async () => {
  const r = await fetch('/api/v1/t2i/templates')
  const j = await r.json()
  const arr = j.data?.templates || j.templates || []
  return { status: r.status, names: arr.map((t) => t.name + ':' + t.mode) }
})
console.log('API', JSON.stringify(apiRes))
const selInfo = await page.evaluate(() => {
  const groups = [...document.querySelectorAll('.panel .param-group')].filter((g) => g.textContent.includes('工作流模板'))
  return { count: groups.length, classes: groups.map((g) => g.className) }
})
console.log('SEL', JSON.stringify(selInfo))
await page.locator('.panel .param-group', { hasText: '工作流模板' }).locator('.el-select').click()
await page.waitForTimeout(600)
const dd = await page.evaluate(() => {
  const d = [...document.querySelectorAll('.el-select-dropdown')].filter((e) => e.offsetParent !== null)
  return d.map((x) => x.innerText)
})
console.log('DD', JSON.stringify(dd))
await browser.close()

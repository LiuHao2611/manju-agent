import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const OUT = 'docs/evidence/picker_fix_20260925.png'

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1680, height: 1000 } })
const errors = []
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push(String(e)))

await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
await page.waitForTimeout(1200)
const mgr = page.locator('button.btn.sm.ghost', { hasText: '管理' }).first()
await mgr.waitFor({ state: 'visible', timeout: 15000 })
await mgr.click()
await page.waitForSelector('.tm-dialog', { timeout: 15000 })
await page.locator('.tm-item').first().click()
await page.waitForSelector('.wf-node', { timeout: 20000 })
await page.waitForTimeout(400)

const vfBox = await page.locator('.wf-vf').first().boundingBox()
await page.mouse.click(vfBox.x + 20, vfBox.y + 20) // 取消选中
await page.waitForTimeout(150)
const boundVal = page.locator('.wf-val-bound').first()
const vb = await boundVal.boundingBox()
await boundVal.click()
await page.waitForSelector('.wf-picker', { timeout: 4000 })
await page.waitForTimeout(200)

const pb = await page.locator('.wf-picker').first().boundingBox()
console.log('picker=', pb, 'value=', vb, 'errors=', errors.length)

await page.screenshot({ path: OUT })
console.log('saved', OUT)
await browser.close()

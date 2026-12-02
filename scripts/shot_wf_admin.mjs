// shot_wf_admin.mjs — Warframe 接口调试台页签自审截图
import { chromium } from 'playwright'
import fs from 'node:fs'

const BASE = 'http://127.0.0.1:8099'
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
  const tab = page.getByRole('button', { name: /Warframe/ }).first()
  await tab.waitFor({ state: 'visible', timeout: 20000 })
  await tab.click()
  await page.waitForSelector('.wf-admin', { timeout: 15000 })
  await page.waitForTimeout(1500)
  await shot('wf_admin_apis')

  // 点第一张卡片的「调用接口」
  const btn = page.locator('.wf-card').first().getByRole('button', { name: /调用接口/ })
  await btn.click()
  // 等结果出来
  await page.waitForSelector('.wf-result', { timeout: 30000 })
  await page.waitForTimeout(800)
  await shot('wf_admin_call_result')
} catch (e) {
  console.error('FAIL:', e.message)
  await shot('wf_admin_error')
} finally {
  await browser.close()
}

// shot_wf_v2.mjs — Warframe 链路调试台 v2 自审
import { chromium } from 'playwright'
import fs from 'node:fs'
const BASE = 'http://127.0.0.1:8099'
const OUT = 'docs/shots'
fs.mkdirSync(OUT, { recursive: true })
const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1680, height: 1000 }, deviceScaleFactor: 2 })
await ctx.route('**/*', async (r) => {
  await r.continue({ headers: { ...r.request().headers(), 'cache-control': 'no-cache' } })
})
const page = await ctx.newPage()
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png` }); console.log('saved ' + n) }
try {
  await page.goto(`${BASE}/qq-bridge`, { waitUntil: 'domcontentloaded' })
  await page.getByRole('button', { name: /Warframe/ }).first().waitFor({ state: 'visible', timeout: 20000 })
  await page.getByRole('button', { name: /Warframe/ }).first().click()
  await page.waitForSelector('.wf-admin', { timeout: 15000 })
  await page.waitForTimeout(1200)
  await shot('wf_v2_grid')

  // 点第一张链路（科研）的 RUN CHAIN
  await page.locator('.wf-chain').first().locator('button.primary').click()
  await page.waitForSelector('.wf-card-img img', { timeout: 30000 })
  await page.waitForTimeout(1000)
  await shot('wf_v2_netracell_result')
} catch (e) {
  console.error('FAIL:', e.message)
  await shot('wf_v2_error')
} finally {
  await browser.close()
}

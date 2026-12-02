// shot_hub.mjs — 截 Warframe Hub 官方 dashboard 参考
import { chromium } from 'playwright'
import fs from 'node:fs'
const OUT = 'docs/shots'
fs.mkdirSync(OUT, { recursive: true })
const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1.5 })
const page = await ctx.newPage()
try {
  await page.goto('https://hub.warframestat.us/', { waitUntil: 'networkidle', timeout: 45000 })
  await page.waitForTimeout(2500)
  await page.screenshot({ path: `${OUT}/ref_hub.png`, fullPage: false })
  console.log('saved ref_hub')
} catch (e) {
  console.error('FAIL', e.message)
  await page.screenshot({ path: `${OUT}/ref_hub_err.png` })
} finally { await browser.close() }

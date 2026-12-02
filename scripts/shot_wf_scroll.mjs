// 滚动验证
import { chromium } from 'playwright'
const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1680, height: 1000 }, deviceScaleFactor: 1.5 })
const page = await ctx.newPage()
try {
  await page.goto('http://127.0.0.1:8099/qq-bridge', { waitUntil: 'domcontentloaded' })
  await page.getByRole('button', { name: /Warframe/ }).first().waitFor({ state: 'visible', timeout: 20000 })
  await page.getByRole('button', { name: /Warframe/ }).first().click()
  await page.waitForSelector('.wf-admin', { timeout: 15000 })
  await page.waitForTimeout(1200)
  await page.screenshot({ path: 'docs/shots/wf_scroll_before.png' })
  // 滚到底
  await page.evaluate(() => { const el = document.querySelector('.wf-admin'); if (el) el.scrollTop = el.scrollHeight })
  await page.waitForTimeout(600)
  await page.screenshot({ path: 'docs/shots/wf_scroll_after.png' })
  const info = await page.evaluate(() => {
    const el = document.querySelector('.wf-admin')
    return el ? { st: el.scrollTop, sh: el.scrollHeight, ch: el.clientHeight, overflowY: getComputedStyle(el).overflowY } : null
  })
  console.log('info:', JSON.stringify(info))
} catch (e) { console.error('FAIL', e.message) } finally { await browser.close() }

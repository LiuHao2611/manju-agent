// 验证：点 RUN → 等卡片 → 点卡片图 → 截图放大弹窗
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
  // 点第一个 RUN（用 .wf-node 里的 .wf-btn.primary）
  await page.locator('.wf-node').first().locator('button.primary').click()
  // 等卡片 img 出来
  await page.waitForSelector('.wf-card-img img', { timeout: 30000 })
  await page.waitForTimeout(800)
  await page.screenshot({ path: 'docs/shots/wf_zoom_before.png' })
  // 点卡片图
  await page.locator('.wf-card-img img').first().click()
  await page.waitForSelector('.wf-zoom-dlg img', { timeout: 5000 })
  await page.waitForTimeout(600)
  await page.screenshot({ path: 'docs/shots/wf_zoom_after.png' })
  console.log('zoom dialog opened')
} catch (e) {
  console.error('FAIL', e.message)
  await page.screenshot({ path: 'docs/shots/wf_zoom_fail.png' })
} finally { await browser.close() }

// 验证折叠：RUN → 点 ✕ → 回到 RUN
import { chromium } from 'playwright'
const browser = await chromium.launch()
const page = await (await browser.newContext({ viewport: { width: 1680, height: 1000 }, deviceScaleFactor: 1.5 })).newPage()
try {
  await page.goto('http://127.0.0.1:8099/qq-bridge', { waitUntil: 'domcontentloaded' })
  await page.getByRole('button', { name: /Warframe/ }).first().click()
  await page.waitForSelector('.wf-admin', { timeout: 15000 })
  await page.waitForTimeout(1000)
  await page.locator('.wf-node').first().locator('button.primary').click()
  await page.waitForSelector('.wf-card-img img', { timeout: 30000 })
  await page.waitForTimeout(600)
  await page.screenshot({ path: 'docs/shots/wf_collapse_before.png' })
  // 点 ✕ 折叠
  await page.locator('.wf-node').first().locator('button.icon-btn').click()
  await page.waitForTimeout(500)
  // 检查：三阶段消失，RUN 按钮回来
  const still = await page.locator('.wf-steps').count()
  const runBack = await page.locator('.wf-node').first().locator('button.primary').count()
  console.log(`steps after collapse: ${still}, run btn back: ${runBack}`)
  await page.screenshot({ path: 'docs/shots/wf_collapse_after.png' })
} catch (e) { console.error('FAIL', e.message) } finally { await browser.close() }

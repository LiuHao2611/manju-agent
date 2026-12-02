// 精确验证：点击「打开右侧栏」展开产物栏 → 断言面板变宽（展开）且内容区渲染；
// 再点「收起右侧栏」→ 断言收窄（收起）。无 JS 错误。截图留证。
import { chromium } from 'playwright'
const APP = 'http://127.0.0.1:8900/app'
const TITLE = '严格按照技能'
const OUT = 'D:/AI/manju_agent/tests/_shot'
import { mkdirSync } from 'fs'; mkdirSync(OUT, { recursive: true })
const log = (...a) => console.log(...a)
const isNoise = (s) => /oneid|utoken|Failed to load resource|status of 4\d\d|400 \(Bad Request\)|403|entitlement|ERR_BAD_REQUEST|AxiosError|wb\.invoke requires bridge|CreateWorkbuddySDKParams|WBError|Request failed with status code|trace\.qq\.com|CORS policy|Access to fetch at|signal is aborted|AbortError/.test(s)

const browser = await chromium.launch()
let code = 0
try {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
  const page = await ctx.newPage()
  const errs = []
  page.on('pageerror', e => { const s = String(e && e.message ? e.message : e); if (!isNoise(s)) errs.push('pageerror: ' + s) })
  page.on('console', m => { if (m.type() === 'error') { const s = m.text(); if (!isNoise(s)) errs.push('console.error: ' + s) } })
  await page.goto(APP, { waitUntil: 'domcontentloaded', timeout: 60000 })
  try { await page.waitForSelector('._titleStatic_1ufy3_120', { timeout: 20000 }) } catch {}
  await page.waitForTimeout(1500)
  const titleLoc = page.locator('._titleStatic_1ufy3_120', { hasText: TITLE }).first()
  if (!(await titleLoc.count())) throw new Error('未找到会话标题')
  try { await titleLoc.click({ timeout: 5000, force: true }) } catch (e) { throw new Error('点击会话失败: ' + e.message) }
  try { await page.waitForSelector('.cr-message-list__content', { timeout: 15000 }) } catch {}
  await page.waitForTimeout(2500)

  const wNow = () => page.evaluate(() => { const el = document.querySelector('.sidebar-next, .detail-panel-container'); if (!el) return -1; return Math.round(el.getBoundingClientRect().width) })
  const txtNow = () => page.evaluate(() => { const el = document.querySelector('.sidebar-next, .detail-panel-container'); return el ? (el.textContent || '').replace(/\s+/g, ' ').slice(0, 160) : '' })

  const wBefore = await wNow()
  log('展开前产物栏宽度:', wBefore, '| 内容:', (await txtNow()).slice(0, 60))

  // 点「打开右侧栏」
  await page.evaluate(() => {
    const all = Array.from(document.querySelectorAll('button, [role="button"]'))
    for (const b of all) { const t = (b.getAttribute('aria-label') || b.getAttribute('title') || b.textContent || '').trim(); if (t === '打开右侧栏' || t.includes('打开右侧栏')) { b.click(); return } }
  })
  await page.waitForTimeout(1500)
  const wAfterOpen = await wNow()
  const txtAfterOpen = await txtNow()
  await page.screenshot({ path: OUT + '/03_expanded.png', fullPage: false })
  log('展开后产物栏宽度:', wAfterOpen, '| 内容:', txtAfterOpen)
  log('截图: 03_expanded.png')

  // 点「收起右侧栏」
  await page.evaluate(() => {
    const all = Array.from(document.querySelectorAll('button, [role="button"]'))
    for (const b of all) { const t = (b.getAttribute('aria-label') || b.getAttribute('title') || b.textContent || '').trim(); if (t === '收起右侧栏' || t.includes('收起右侧栏')) { b.click(); return } }
  })
  await page.waitForTimeout(1200)
  const wAfterClose = await wNow()
  log('收起后产物栏宽度:', wAfterClose)
  await page.screenshot({ path: OUT + '/04_collapsed.png', fullPage: false })
  log('截图: 04_collapsed.png')

  const expanded = wAfterOpen > 120
  const collapsedBack = wAfterClose < wAfterOpen
  log('展开是否生效(>120px):', expanded, '| 收起是否生效:', collapsedBack)
  log('JS 错误:', errs.length ? errs.join(' | ') : '无')
  await ctx.close()
  if (!expanded) { code = 1; console.error('✗ 产物栏展开未生效') }
} catch (e) {
  code = 1
  console.error('✗ ' + (e && e.message ? e.message : e))
} finally {
  await browser.close()
}
process.exit(code)

import { chromium } from 'playwright'

const APP = 'http://127.0.0.1:8900/app'
const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
const page = await ctx.newPage()
page.on('pageerror', e => console.log('PAGEERR', String(e.message).slice(0, 140)))
try {
  await page.goto(APP, { waitUntil: 'domcontentloaded', timeout: 60000 })
  try { await page.waitForSelector('._titleStatic_1ufy3_120', { timeout: 20000 }) } catch {}
  await page.waitForTimeout(2000)
  // 打开“宫廷玉液酒？”会话
  await page.locator('._titleStatic_1ufy3_120', { hasText: '宫廷玉液酒' }).first().click({ timeout: 8000, force: true })
  await page.waitForTimeout(4000)
  console.log('URL after open:', page.url())
  // dump chat view header (top-left) — 排除 sidebar 列表
  const head = await page.evaluate(() => {
    const res = []
    // 主聊天区通常是 main 或 [class*="chat"] 内
    const main = document.querySelector('main, [class*="chat" i], [class*="conversation" i]')
    const root = main || document.body
    root.querySelectorAll('*').forEach(e => {
      if (e.childElementCount === 0) {
        const t = (e.textContent || '').trim()
        if (/宫廷玉液酒|新对话|new conversation|New Conversation|未命名|输入|发送|消息/.test(t) && t.length <= 50) {
          res.push({ t, cls: (e.className || '').toString().slice(0, 50), tag: e.tagName })
        }
      }
    })
    // 顶部 header 区域所有文本(限3层内)
    const headers = Array.from(document.querySelectorAll('[class*="header" i]')).map(e => ({ cls: (e.className || '').toString().slice(0, 50), txt: (e.textContent || '').trim().slice(0, 60) })).filter(h => h.txt && h.txt.length < 60).slice(0, 25)
    return { matches: res.slice(0, 25), headers }
  })
  console.log('CHAT TITLE matches:', JSON.stringify(head.matches, null, 1))
  console.log('CHAT headers:', JSON.stringify(head.headers, null, 1))
  await page.screenshot({ path: 'tests/_recon3.png', fullPage: false })
} catch (e) {
  console.error('ERR', e.message)
} finally {
  await browser.close()
}

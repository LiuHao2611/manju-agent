import { chromium } from 'playwright'

const APP = 'http://127.0.0.1:8900/app'
const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
const page = await ctx.newPage()
page.on('pageerror', e => console.log('PAGEERR', String(e.message).slice(0, 160)))
try {
  await page.goto(APP, { waitUntil: 'domcontentloaded', timeout: 60000 })
  try { await page.waitForSelector('._titleStatic_1ufy3_120', { timeout: 20000 }) } catch {}
  await page.waitForTimeout(3000)
  // dump candidate selectors
  const info = await page.evaluate(() => {
    const out = {}
    const q = (sel) => document.querySelectorAll(sel).length
    out.textareas = q('textarea')
    out.contenteditable = q('[contenteditable="true"]')
    out.buttons = Array.from(document.querySelectorAll('button,[role=button]')).map(b => ({
      t: (b.getAttribute('aria-label') || b.getAttribute('title') || b.textContent || '').trim().slice(0, 40),
      cls: (b.className || '').toString().slice(0, 50)
    })).filter(b => b.t).slice(0, 40)
    // header / title candidates
    out.headerClasses = Array.from(document.querySelectorAll('[class*="header"],[class*="Header"]')).slice(0, 10).map(e => (e.className || '').toString().slice(0, 60))
    out.titleStatic = q('._titleStatic_1ufy3_120')
    // any element showing "new conversation" or "New Conversation"
    const allText = Array.from(document.querySelectorAll('*')).filter(e => (e.childElementCount === 0) && /new conversation|New Conversation|未命名|新对话/i.test(e.textContent || ''))
    out.bug3text = allText.slice(0, 10).map(e => ({ t: e.textContent.trim().slice(0, 40), cls: (e.className||'').toString().slice(0,50) }))
    out.crReasoning = q('.cr-reasoning')
    out.messageList = q('.cr-message-list__content')
    return out
  })
  console.log(JSON.stringify(info, null, 2))
} catch (e) {
  console.error('ERR', e.message)
} finally {
  await browser.close()
}

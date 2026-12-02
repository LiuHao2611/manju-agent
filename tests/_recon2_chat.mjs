import { chromium } from 'playwright'

const APP = 'http://127.0.0.1:8900/app'
const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
const page = await ctx.newPage()
page.on('pageerror', e => console.log('PAGEERR', String(e.message).slice(0, 140)))
try {
  await page.goto(APP, { waitUntil: 'domcontentloaded', timeout: 60000 })
  try { await page.waitForSelector('._titleStatic_1ufy3_120', { timeout: 20000 }) } catch {}
  await page.waitForTimeout(2500)

  // 所有可点击控件文本/aria，找“新对话/新建对话”
  const ctrls = await page.evaluate(() => {
    const out = []
    document.querySelectorAll('button,[role=button],a,input[type=button]').forEach(b => {
      const t = (b.getAttribute('aria-label') || b.getAttribute('title') || b.textContent || '').trim()
      if (/新对话|新建对话|new\s*chat|新建任务|\+/.test(t) && t.length < 30) {
        const rect = b.getBoundingClientRect()
        out.push({ t: t.slice(0, 30), tag: b.tagName, cls: (b.className || '').toString().slice(0, 40), x: Math.round(rect.x), y: Math.round(rect.y) })
      }
    })
    return out
  })
  console.log('NEW-CONV controls:', JSON.stringify(ctrls, null, 1))

  // 点击“新建任务”看是否进入新会话
  await page.getByText('新建任务', { exact: true }).first().click({ timeout: 8000 })
  await page.waitForTimeout(3000)
  console.log('URL after 新建任务:', page.url())
  // 读聊天主区 header 结构（标题相关）
  const header = await page.evaluate(() => {
    const res = []
    document.querySelectorAll('[class*="title" i],[class*="Title" i],[class*="header" i],[class*="Header" i]').forEach(e => {
      const txt = (e.textContent || '').trim().slice(0, 40)
      if (txt && e.childElementCount <= 3) res.push({ cls: (e.className || '').toString().slice(0, 50), txt })
    })
    // 也看 input（标题常是可编辑 input）
    const inputs = Array.from(document.querySelectorAll('input')).map(i => ({ ph: i.placeholder || '', v: (i.value || '').slice(0, 40), cls: (i.className || '').toString().slice(0, 40) }))
    return { titleEls: res.slice(0, 20), inputs: inputs.slice(0, 20) }
  })
  console.log('HEADER/TITLE els:', JSON.stringify(header, null, 1))
} catch (e) {
  console.error('ERR', e.message)
} finally {
  await browser.close()
}

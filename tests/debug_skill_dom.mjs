import { chromium } from 'playwright'
const APP = 'http://127.0.0.1:8900/app'
const SKILL = 'zimage-yaoguang'
const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1280, height: 820 }, ignoreHTTPCache: true })
const page = await ctx.newPage()
const errs = []
page.on('pageerror', e => errs.push('PAGEERR: ' + String(e && e.message ? e.message : e)))
page.on('console', m => { if (m.type()==='error'){ const t=m.text(); if(/skill|tool|zod|schema|Invalid/i.test(t)) errs.push('CONSOLE: '+t.slice(0,200)) } })

async function openConv(){
  await page.goto(APP, { waitUntil: 'domcontentloaded', timeout: 60000 })
  try { await page.waitForSelector('._titleStatic_1ufy3_120', { timeout: 25000 }) } catch {}
  await page.waitForTimeout(2000)
  const t = page.locator('._titleStatic_1ufy3_120', { hasText: SKILL }).first()
  if (!(await t.count())) return false
  await t.click({ timeout: 6000, force: true }).catch(()=>{})
  for (let i=0;i<20;i++){ await page.waitForTimeout(700); const n = await page.evaluate(()=>document.querySelectorAll('.cr-frame').length); if(n>0) return true }
  return false
}
let ok = await openConv()
if(!ok){ ok = await openConv() } // retry once (offline build flakiness)
const info = await page.evaluate(() => {
  const list = document.querySelector('.cr-message-list__content')
  const out = { found: !!list, frames: [] }
  if (list) out.frames = Array.from(list.querySelectorAll('.cr-frame')).map(f => ({ cls: f.className.toString().slice(0,50), html: f.innerHTML.slice(0, 6000) }))
  const cls = new Set()
  document.querySelectorAll('[class]').forEach(el=>{ (el.className||'').toString().split(/\s+/).forEach(c=>{ if(/skill|tool/i.test(c)) cls.add(c) }) })
  out.toolClasses = Array.from(cls).slice(0,30)
  return out
})
console.log('openedOk=',ok,'| FRAMES:', info.frames.length, '| toolClasses:', JSON.stringify(info.toolClasses))
for (let i=0;i<info.frames.length;i++){ console.log(`\n--- FRAME ${i} [${info.frames[i].cls}] ---\n`+info.frames[i].html) }
console.log('\nJS ERRORS:', errs.slice(0,12).join('\n') || '(none)')
await browser.close()

const { chromium } = require('playwright-core')
const path = require('path')
const BASE = 'http://127.0.0.1:8099'
const chromePath = 'D:/AI/.pw-browsers/chromium-1234/chrome-win64/chrome.exe'
const PID = '064d418d-30a4-4f02-b611-f182edb2d6f1'
;(async () => {
  const browser = await chromium.launch({ executablePath: chromePath, headless: true })
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 } })
  await page.goto(BASE + '/projects/' + PID + '/assets', { waitUntil: 'networkidle' })
  await page.waitForTimeout(800)
  const info = await page.evaluate(() => {
    const el = document.querySelector('.book-shell')
    if (!el) return { err: 'no .book-shell' }
    const cls = el.className
    const s = getComputedStyle(el, '::before')
    const st = getComputedStyle(el)
    return {
      cls,
      before_content: s.content,
      before_position: s.position,
      before_zIndex: s.zIndex,
      before_background: s.background.slice(0, 200),
      before_backgroundImage: s.backgroundImage.slice(0, 200),
      before_display: s.display,
      before_width: s.width,
      before_height: s.height,
      shell_overflow: st.overflow,
      shell_position: st.position,
      html_classes: document.documentElement.className,
    }
  })
  console.log(JSON.stringify(info, null, 2))
  await browser.close()
})().catch((e) => { console.error(e); process.exit(1) })

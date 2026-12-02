// 五个阶段页面截图（深色 + 浅色双主题，改前/改后对比验收）
// 用法：node scripts/shot_five_stages.cjs [pid] [输出目录]
const { chromium } = require('playwright-core')
const path = require('path')
const fs = require('fs')

const BASE = 'http://127.0.0.1:8099'
const browsersPath = 'D:/AI/.pw-browsers'
const chromePath = path.join(browsersPath, 'chromium-1234/chrome-win64/chrome.exe')
const PID = process.argv[2] || '064d418d-30a4-4f02-b611-f182edb2d6f1'
const OUT = process.argv[3] || 'shots_after'

const stages = [
  ['p1_assets', '/projects/' + PID + '/assets'],
  ['p2_planning', '/projects/' + PID + '/planning'],
  ['p3_editor', '/projects/' + PID + '/editor'],
  ['p4_production', '/projects/' + PID + '/production'],
  ['p5_canvas', '/projects/' + PID + '/canvas'],
]

const MODES = ['dark', 'light']

;(async () => {
  const outDir = path.join(__dirname, '..', OUT)
  if (!fs.existsSync(outDir)) fs.mkdirSync(outDir, { recursive: true })
  const browser = await chromium.launch({ executablePath: chromePath, headless: true })

  for (const mode of MODES) {
    const context = await browser.newContext({ viewport: { width: 1600, height: 900 } })
    // 页面脚本执行前注入主题，保证 useTheme 初始化读到正确明暗（预设固定 p5，与线上默认一致）
    await context.addInitScript((m) => {
      try {
        const raw = localStorage.getItem('wn_settings')
        const s = raw ? JSON.parse(raw) : {}
        s.theme = m
        localStorage.setItem('wn_settings', JSON.stringify(s))
        localStorage.setItem('manju_theme', 'p5')
      } catch (e) {}
    }, mode)
    const page = await context.newPage()
    const jsErrors = []
    page.on('pageerror', (e) => jsErrors.push(e.message))

    for (const [name, url] of stages) {
      await page.goto(BASE + url, { waitUntil: 'networkidle' })
      await page.waitForTimeout(1200)
      await page.screenshot({ path: path.join(outDir, `${name}_${mode}.png`) })
      console.log('shot:', name, mode)
    }
    console.log(`js_errors[${mode}]:`, jsErrors.length, JSON.stringify(jsErrors.slice(0, 3)))
    await context.close()
  }

  await browser.close()
  console.log('saved to', outDir)
})().catch((e) => { console.error(e); process.exit(1) })

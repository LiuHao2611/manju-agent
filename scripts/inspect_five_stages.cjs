// 机器可读地检查五个阶段页面的关键样式（深色 + 浅色双主题，替代人眼看图）
// 用法：node scripts/inspect_five_stages.cjs [pid]
// 断言失败以非零退出码退出（机器判定）
const { chromium } = require('playwright-core')
const path = require('path')

const BASE = 'http://127.0.0.1:8099'
const browsersPath = 'D:/AI/.pw-browsers'
const chromePath = path.join(browsersPath, 'chromium-1234/chrome-win64/chrome.exe')
const PID = process.argv[2] || '064d418d-30a4-4f02-b611-f182edb2d6f1'

const stages = [
  ['p1_assets', '/projects/' + PID + '/assets'],
  ['p2_planning', '/projects/' + PID + '/planning'],
  ['p3_editor', '/projects/' + PID + '/editor'],
  ['p4_production', '/projects/' + PID + '/production'],
  ['p5_canvas', '/projects/' + PID + '/canvas'],
]

const MODES = ['dark', 'light']

// 每个页面的主容器（玻璃卡片检测目标）
const containerSel = {
  p1_assets: '.extract-panel',
  p2_planning: '.story-col',
  p3_editor: '.col-left',
  p4_production: '.seg-card',
  p5_canvas: '.canvas-library',
}

// 解析 rgb/rgba 字符串的相对亮度（WCAG）
function lum(color) {
  if (!color) return null
  const m = color.match(/rgba?\(([^)]+)\)/)
  if (!m) return null
  const p = m[1].split(',').map((x) => parseFloat(x))
  const rgb = p.slice(0, 3).map((v) => {
    v /= 255
    return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4)
  })
  return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]
}

function contrast(a, b) {
  if (a == null || b == null) return null
  const l1 = Math.max(a, b), l2 = Math.min(a, b)
  return (l1 + 0.05) / (l2 + 0.05)
}

async function cs(page, sel, prop) {
  try {
    const el = page.locator(sel).first()
    if ((await el.count()) === 0) return null
    return await el.evaluate((n, p) => getComputedStyle(n)[p], prop)
  } catch { return null }
}

;(async () => {
  const browser = await chromium.launch({ executablePath: chromePath, headless: true })
  let failures = 0

  for (const mode of MODES) {
    const context = await browser.newContext({ viewport: { width: 1600, height: 900 } })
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
    // 预热：避免首次导航冷启动导致首屏未渲染
    await page.goto(BASE + '/', { waitUntil: 'domcontentloaded' })
    await page.waitForTimeout(800)

    for (const [name, url] of stages) {
      await page.goto(BASE + url, { waitUntil: 'networkidle' })
      await page.waitForTimeout(1200)

      const shellBg = await cs(page, '.book-shell', 'backgroundColor')
      const ambientBefore = await page.evaluate(() => {
        const el = document.querySelector('.book-shell')
        if (!el) return null
        const s = getComputedStyle(el, '::before')
        return s.backgroundImage && s.backgroundImage !== 'none' ? s.backgroundImage.slice(0, 90) : 'none'
      })
      const headExists = await page.locator('.page-head, .plan-head, .editor-head').count()
      const badgeCount = await page.locator('.premium-badge').count()
      const badgeColor = await cs(page, '.premium-badge', 'color')
      const titleColor = await cs(page, 'h1, .ftitle .ti, .ws-toolbar .title', 'color')
      const mutedColor = await cs(page, '.muted, .tsub, .ws-toolbar .title .sub', 'color')
      const btnColor = await cs(page, '.btn-premium', 'color')
      const btnBg = await cs(page, '.btn-premium', 'backgroundImage')
      const btnRadius = await cs(page, '.btn-premium', 'borderRadius')

      // ---- 玻璃卡片（模块化容器） ----
      const glassBlur = await cs(page, containerSel[name], 'backdropFilter')
      const glassRadius = await cs(page, containerSel[name], 'borderRadius')
      const glassShadow = await cs(page, containerSel[name], 'boxShadow')

      // ---- 可读性断言 ----
      const Lbg = lum(shellBg)
      const Lt = lum(titleColor)
      const Lm = lum(mutedColor)
      const Lb = lum(badgeColor)
      const problems = []
      if (mode === 'dark') {
        if (Lbg == null || Lbg > 0.3) problems.push('shell 非深色')
        if (Lt == null || Lt < 0.7) problems.push('标题深色下不可读(仍深)')
        if (Lm == null || Lm < 0.35) problems.push('副标题深色下不可读')
        if (Lb == null || Lb < 0.4) problems.push('徽章深色下不可读')
      } else {
        if (Lbg == null || Lbg < 0.8) problems.push('shell 非浅色')
        if (Lt == null || Lt > 0.3) problems.push('标题浅色下不可读(仍浅)')
        if (Lm == null || Lm > 0.55) problems.push('副标题浅色下不可读(仍浅)')
        if (Lb == null || Lb > 0.55) problems.push('徽章浅色下不可读(仍浅)')
      }
      if (headExists < 1) problems.push('无统一页头')
      if (badgeCount < 1) problems.push('无 premium-badge')
      if (!btnBg || btnBg === 'none') problems.push('主按钮非渐变')
      if (btnRadius !== '12px') problems.push('主按钮圆角≠12px')
      if (!glassBlur || !glassBlur.includes('blur')) problems.push('容器非玻璃(无blur)')
      if (glassRadius !== '18px') problems.push('容器圆角≠18px')
      if (!glassShadow || glassShadow === 'none') problems.push('容器无阴影')

      if (problems.length) failures++
      console.log(JSON.stringify({
        page: name, mode,
        shell_bg: shellBg,
        ambient: ambientBefore,
        head: headExists, badge: badgeCount,
        badge_color: badgeColor,
        title_color: titleColor,
        muted_color: mutedColor,
        btn_bg: btnBg, btn_radius: btnRadius,
        glass_blur: glassBlur, glass_radius: glassRadius, glass_shadow: glassShadow ? 'yes' : 'none',
        ok: problems.length === 0,
        problems,
      }))
    }
    await context.close()
  }

  await browser.close()
  console.log('FAILURES:', failures)
  process.exit(failures === 0 ? 0 : 1)
})().catch((e) => { console.error(e); process.exit(1) })

// 资源占用悬浮球（HardwareMonitor）深浅色主题适配验收
// 断言：浅色/深色两套主题下，面板数值、悬浮球中心字、迷你进度条底槽、圆环底色的计算样式符合各自主题令牌。
// 运行：node tests/verify_hw_orb_theme.mjs   （需 8099 前端 + 7788 后端在线）
import { launchChromium } from './launch_chromium_safe.mjs'
import fs from 'fs'

const BASE = 'http://127.0.0.1:8099'
const OUT = 'D:/AI/manju_agent/outputs/hw_orb_theme'
fs.mkdirSync(OUT, { recursive: true })

let failures = 0
const errors = []
function check(cond, name) {
  if (cond) console.log('PASS ·', name)
  else { console.log('FAIL ·', name); failures++ }
}

// 深/浅主题下的期望计算样式
const EXPECT = {
  dark: {
    html: 'dark',
    valColor: 'rgb(238, 240, 245)',      // --txt #eef0f5
    centerColor: 'rgb(255, 255, 255)',   // --orb-fg #fff
    miniBg: 'rgba(255, 255, 255, 0.13)', // --orb-track
    ringTrack: 'rgba(255, 255, 255, 0.14)',
  },
  light: {
    html: 'light',
    valColor: 'rgb(29, 33, 41)',         // --txt #1d2129
    centerColor: 'rgb(29, 33, 41)',      // --orb-fg #1d2129
    miniBg: 'rgba(20, 26, 40, 0.12)',    // --orb-track
    ringTrack: 'rgba(20, 26, 40, 0.12)',
  },
}

const { browser, ctx } = await launchChromium({
  label: 'hworb',
  env: { PLAYWRIGHT_BROWSERS_PATH: 'C:/Users/L/AppData/Local/ms-playwright' },
  contextOpts: { viewport: { width: 1440, height: 900 } },
})
ctx.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
ctx.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

for (const mode of ['dark', 'light']) {
  const exp = EXPECT[mode]
  const page = await ctx.newPage()
  // 预设主题 + 展开悬浮球面板
  await page.addInitScript((m) => {
    localStorage.setItem('wn_settings', JSON.stringify({ theme: m }))
    localStorage.setItem('manju_hw_orb_state', JSON.stringify({ x: 12, y: 780, open: true }))
  }, mode)
  await page.goto(`${BASE}/`, { waitUntil: 'networkidle' })
  // 等硬件数据到达（.hw-i-val 仅在拿到 cpu 后渲染）
  const gotData = await page.waitForSelector('.hw-i-val', { timeout: 12000 }).then(() => true).catch(() => false)
  check(gotData, `[${mode}] 硬件面板数据渲染（/system/hardware 有响应）`)
  check(await page.$('.hw-panel') !== null, `[${mode}] 悬浮球面板展开`)

  const got = await page.evaluate(() => {
    const g = (s) => document.querySelector(s)
    const cs = (s) => g(s) ? getComputedStyle(g(s)) : null
    return {
      htmlClass: document.documentElement.className,
      valColor: cs('.hw-i-val')?.color || null,
      centerColor: cs('.hw-center')?.color || null,
      miniBg: cs('.hw-mini')?.backgroundColor || null,
      ringTrack: cs('.hw-ring-bg')?.stroke || null,
      btnBg: cs('.hw-btn')?.backgroundImage || null,
    }
  })

  check(got.htmlClass.includes(exp.html), `[${mode}] html 挂上 .${exp.html} 类（实= "${got.htmlClass}"）`)
  check(got.valColor === exp.valColor, `[${mode}] 面板数值颜色 = ${exp.valColor}（实= ${got.valColor}）`)
  check(got.centerColor === exp.centerColor, `[${mode}] 悬浮球中心字色 = ${exp.centerColor}（实= ${got.centerColor}）`)
  check(got.miniBg === exp.miniBg, `[${mode}] 迷你进度条底槽 = ${exp.miniBg}（实= ${got.miniBg}）`)
  check(got.ringTrack === exp.ringTrack, `[${mode}] 圆环底色 = ${exp.ringTrack}（实= ${got.ringTrack}）`)

  // 关键回归：浅色下面板数值绝不能是白色（否则白底白字不可见）
  if (mode === 'light') {
    check(got.valColor !== 'rgb(255, 255, 255)', '[light] 面板数值非白色（不再白底白字）')
  }

  // 截图（球 + 面板联合区域；.hw-orb-root 自身无尺寸，须用子元素 rect）
  const region = await page.evaluate(() => {
    const btn = document.querySelector('.hw-btn')?.getBoundingClientRect()
    const panel = document.querySelector('.hw-panel')?.getBoundingClientRect()
    if (!btn) return null
    const x = Math.min(btn.x, panel ? panel.x : btn.x)
    const y = Math.min(btn.y, panel ? panel.y : btn.y)
    const right = Math.max(btn.right, panel ? panel.right : btn.right)
    const bottom = Math.max(btn.bottom, panel ? panel.bottom : btn.bottom)
    return { x, y, right, bottom }
  })
  if (region) {
    await page.screenshot({
      path: `${OUT}/${mode}.png`,
      clip: {
        x: Math.max(0, region.x - 12),
        y: Math.max(0, region.y - 12),
        width: Math.min(1440, region.right - region.x + 24),
        height: Math.min(900, region.bottom - region.y + 24),
      },
    })
    console.log(`  ↳ 截图 ${OUT}/${mode}.png`)
  }
  await page.close()
}

console.log('--- console errors (' + errors.length + ') ---')
errors.slice(0, 20).forEach((e) => console.log('  ', e))

await browser.close()
const pass = failures === 0 && errors.length === 0
console.log(pass ? '\n✅ HW_ORB_THEME_OK' : `\n❌ HW_ORB_THEME: failures=${failures} errors=${errors.length}`)
process.exit(pass ? 0 : 1)

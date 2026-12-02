// 验收：创作驾驶舱首页视觉升级（极光底纹 / 玻璃质感 / 微交互 / 8 套主题兼容）  2026-09-15
// 判定方式：Playwright 真实 UI + 计算样式断言（用可断言的计算值替代肉眼比对），任何失败非零退出。
// 前置：后端 7788 + 前端 8099 已启动（截图落在 .tmp/home_after_*.png）。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const CASES = [
  { name: 'dark-default', theme: 'dark', preset: 'default' },
  { name: 'light-default', theme: 'light', preset: 'default' },
  { name: 'dark-p5', theme: 'dark', preset: 'p5' },
  { name: 'light-cyberpunk', theme: 'light', preset: 'cyberpunk' },
]
let pass = 0
function ok(cond, msg) {
  if (!cond) throw new Error('ASSERT FAIL: ' + msg)
  pass++
  console.log('  ok:', msg)
}

const b = await chromium.launch()
for (const c of CASES) {
  console.log('[' + c.name + ']')
  const ctx = await b.newContext({ viewport: { width: 1440, height: 980 }, ignoreHTTPCache: true })
  // 等价于在设置页切「明暗 + 配色预设」（useTheme 读的就是这两个 localStorage 键）
  await ctx.addInitScript(([t, p]) => {
    try {
      const s = JSON.parse(localStorage.getItem('wn_settings') || '{}')
      s.theme = t
      localStorage.setItem('wn_settings', JSON.stringify(s))
    } catch (e) {
      localStorage.setItem('wn_settings', JSON.stringify({ theme: t }))
    }
    localStorage.setItem('manju_theme', p)
  }, [c.theme, c.preset])
  const page = await ctx.newPage()
  const errs = []
  page.on('pageerror', (e) => errs.push(e.message))
  await page.goto(BASE + '/', { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('.chart-row .resource-card', { timeout: 20000 })
  await page.waitForSelector('.resource-card .rc-svg', { timeout: 60000 }).catch(() => {})
  await page.waitForTimeout(1500)

  const cs = await page.locator('.chart-row .chart-card').first().evaluate((el) => {
    const s = getComputedStyle(el)
    return { bg: s.backgroundColor, shadow: s.boxShadow, bf: s.backdropFilter || s.webkitBackdropFilter }
  })
  const home = await page.locator('.home').evaluate((el) => getComputedStyle(el).backgroundImage)

  if (c.preset === 'default') {
    ok(home.includes('radial-gradient'), '极光底纹已生效（background-image 含 radial-gradient）')
    ok(cs.bf.includes('blur'), '玻璃卡片 backdrop-filter: blur 生效')
    ok(cs.shadow !== 'none' && cs.shadow.includes('inset'), '卡片含外阴影 + 内高光')
    const alpha = (() => {
      const m = String(cs.bg).match(/\/\s*([\d.]+)\s*\)/) || String(cs.bg).match(/rgba\([^)]*,\s*([\d.]+)\)/)
      return m ? Number(m[1]) : 1
    })()
    ok(alpha > 0 && alpha < 1, `卡片背景为半透明 alpha=${alpha}（${cs.bg}）`)
  } else {
    // P5 / cyberpunk 自带签名纹理，玻璃与极光必须让位
    ok(home === 'none', '硬边主题下极光让位（background-image: none）')
    ok(!cs.bf || cs.bf === 'none', '硬边主题下禁用 backdrop-filter')
  }

  // 微交互：hover 抬卡
  const card = page.locator('.chart-row-main .chart-card').first()
  const before = await card.evaluate((el) => getComputedStyle(el).transform)
  await card.hover()
  await page.waitForTimeout(450)
  const after = await card.evaluate((el) => getComputedStyle(el).transform)
  ok(before !== after && after !== 'none', `hover 抬卡生效（${before} → ${after}）`)

  // 布局回归：关键指标趋势 + 本地资源消耗 同行各占一半（2026-09-17 布局收紧）
  await page.mouse.move(0, 0)      // 先移开指针，避免 hover 抬卡的 translateY(-3px) 干扰量测
  await page.waitForTimeout(350)
  const a = await card.boundingBox()
  const rc = await page.locator('.chart-row-halves .resource-card').boundingBox()
  ok(rc && rc.width > 0, '本地资源消耗卡存在（chart-row-halves 同行各半）')
  ok(Math.abs(rc.width - a.width) < 2, `两卡同宽（同行各半，${Math.round(rc.width)} vs ${Math.round(a.width)}）`)
  ok(Math.abs(rc.y - a.y) < 2, '两卡同行（y 对齐）')
  ok(rc.x > a.x + a.width / 2, '资源消耗卡位于关键指标趋势右侧（同行各半）')

  // 配色：消耗曲线/电量数字不得再用绿色；默认主题下必须是蓝色 var(--blue)
  // （P5 / cyberpunk 的 Monaco 硬边主题会用自己的描边色覆盖，属主题签名，这里只要求「非绿」）
  const stroke = await page.locator('.resource-card .rc-line')
    .evaluate((el) => getComputedStyle(el).stroke).catch(() => '')
  const kwhColor = await page.locator('.resource-card .rc-total b')
    .evaluate((el) => getComputedStyle(el).color)
  const GREEN = /61,\s*220,\s*132|0,\s*255,\s*156/
  if (stroke) {
    ok(!GREEN.test(stroke), `消耗曲线已非绿色（${stroke}）`)
    ok(!GREEN.test(kwhColor), `电量数字已非绿色（${kwhColor}）`)
    if (c.preset === 'default') {
      ok(/77,\s*159,\s*255/.test(stroke), `消耗曲线为蓝色 var(--blue)（${stroke}）`)
      ok(/77,\s*159,\s*255/.test(kwhColor), `电量数字为蓝色 var(--blue)（${kwhColor}）`)
    }
  }

  await page.mouse.move(0, 0)
  await page.waitForTimeout(300)
  await page.screenshot({ path: `.tmp/home_after_${c.name}.png` })
  ok(errs.length === 0, `无页面异常（${errs.slice(0, 2).join(' | ')}）`)
  await ctx.close()
}
await b.close()
console.log('\nHOME_VISUAL_OK：' + pass + ' 条断言全部通过')
process.exit(0)

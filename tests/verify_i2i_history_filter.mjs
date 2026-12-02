// i2i（图生图）历史记录筛选 无头 UI 验证（2026-09-21）
// 与 t2i 同源：共用 HistoryFilterBar 组件 + 服务端筛选。
// 差异：i2i 卡片为 .cell（不展示提示词原文）、页签文字为「编辑历史」、默认 type=i2i_img2img。
// 验证点：
//  V1 历史页签出现筛选栏：搜索框 + 模板下拉 + 排序按钮
//  V2 基线：默认加载出历史卡片，记录「共 Y」基线总数
//  V3 关键词搜索（防抖）：用「保证不匹配」的随机串，总数降到 0（证明服务端筛选已接线）
//  V4 清空搜索（×）：总数恢复基线
//  V5 模板筛选：下拉列出模板，选中后 pill 高亮并显示模板名，总数 ≤ 基线
//  V6 清除筛选：恢复基线，pill 文案回到「全部模板」
//  V7 排序切换：按钮文案翻转（顺序正确性已在 API 层验证）
//  V8 无 page error / 非预期 console error
import { launchChromium } from './launch_chromium_safe.mjs'

const BASE = 'http://127.0.0.1:8099'
const KW = 'zz_nomatch_' + Date.now()   // 保证库中不命中，证明筛选生效（总数→0）
const results = []
const consoleErrors = []
function check(name, cond, extra = '') {
  results.push({ name, ok: !!cond, extra })
  console.log((cond ? 'PASS' : 'FAIL') + ' | ' + name + (extra ? ' | ' + extra : ''))
}

const { browser, ctx } = await launchChromium({ label: 'i2i_hist_filter' })
const page = await ctx.newPage()
page.on('pageerror', (e) => consoleErrors.push('pageerror: ' + e.message))
page.on('console', (m) => {
  if (m.type() === 'error') consoleErrors.push('console: ' + m.text())
})

async function readTotal() {
  const meta = page.locator('.lm-meta').first()
  if (await meta.count()) {
    const txt = (await meta.textContent().catch(() => '')) || ''
    const m = txt.match(/共\s*(\d+)/)
    if (m) return Number(m[1])
  }
  // i2i 的 .lm-meta 仅在 historyItems.length>0 时渲染；列表为空（筛选无结果）即视为 0 条
  if (await page.locator('.empty.small').count()) return 0
  return -1
}

try {
  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.res-tabs', { timeout: 15000 })

  // 切到「编辑历史」页签（i2i 用 button，非 t2i 的 span）
  await page.locator('.res-tabs button', { hasText: '编辑历史' }).click()
  await page.waitForSelector('.hist-filterbar', { timeout: 10000 })
  await page.waitForSelector('.cell', { timeout: 15000 })

  // V1 筛选栏三控件齐全
  const bar = page.locator('.hist-filterbar')
  const search = bar.locator('.hf-search input')
  const tplPill = bar.locator('.hf-dd .hf-pill')
  const sortPill = bar.locator('> button.hf-pill')
  check('V1 筛选栏（搜索框+模板下拉+排序）',
    (await search.count()) === 1 && (await tplPill.count()) === 1 && (await sortPill.count()) === 1)

  // V2 基线总数
  const baseline = await readTotal()
  check('V2 基线总数读取', baseline > 0, 'baseline=' + baseline)

  // V3 关键词搜索（350ms 防抖 + 请求时间）；保证不匹配 → 列表清空（0 条）
  // 注意：i2i 的 .lm-meta 仅在 historyItems.length>0 渲染，0 结果时改用空态文案佐证
  await search.fill(KW)
  await page.waitForSelector('.empty.small', { timeout: 15000 })
  const emptyText = ((await page.locator('.empty.small').textContent()) || '').trim()
  const afterSearch = await readTotal()
  check('V3 搜索（保证不匹配）清空列表', afterSearch === 0 && emptyText.includes('筛选'),
    `kw=${KW} after=${afterSearch} empty="${emptyText.slice(0, 28)}"`)

  // V4 清空搜索恢复基线
  await page.locator('.hf-search-clear').click()
  await page.waitForFunction(
    (base) => {
      const el = document.querySelector('.lm-meta')
      if (!el) return false
      const m = (el.textContent || '').match(/共\s*(\d+)/)
      return m && Number(m[1]) === base
    },
    baseline,
    { timeout: 15000 }
  )
  check('V4 清空搜索恢复基线', (await readTotal()) === baseline, 'restored=' + (await readTotal()))

  // V5 模板筛选：网络请求断言 UI 真实发出 template_id 过滤（与数据量无关，严格不漏 bug）
  await tplPill.click()
  await page.waitForSelector('.hf-menu', { timeout: 5000 })
  const menuItems = page.locator('.hf-menu-item')
  const menuCount = await menuItems.count()
  check('V5a 模板下拉有选项', menuCount >= 2, 'items=' + menuCount)
  if (menuCount >= 2) {
    const tplName = (await menuItems.nth(1).locator('.hf-menu-name').textContent()) || ''
    // 点击后等待 UI 真正发出带 template_id 的 /t2i/tasks 请求并收到响应（bug 复现：不发出则超时 → 失败）
    await Promise.all([
      page.waitForResponse(
        (res) => res.url().includes('/t2i/tasks') && res.url().includes('template_id='),
        { timeout: 15000 }
      ),
      menuItems.nth(1).click(),
    ])
    await page.waitForTimeout(600)
    const pillActive = await tplPill.evaluate((el) => el.classList.contains('active'))
    const pillText = (await tplPill.textContent()) || ''
    check('V5b 选中模板后 pill 高亮且显示模板名',
      pillActive && (pillText || '').includes((tplName || '').trim().slice(0, 4)),
      pillText.trim().slice(0, 24))
    const afterTpl = await readTotal()
    check('V5c 模板筛选已生效（请求带 template_id，总数 ≤ 基线）', afterTpl >= 0 && afterTpl <= baseline, `after=${afterTpl}`)
    // V6 清除筛选恢复基线
    const hasReset = (await page.locator('.hf-reset').count()) > 0
    if (hasReset) await page.locator('.hf-reset').click()
    await page.waitForFunction(
      (base) => {
        const el = document.querySelector('.lm-meta')
        if (!el) return false
        const m = (el.textContent || '').match(/共\s*(\d+)/)
        return m && Number(m[1]) === base
      },
      baseline,
      { timeout: 15000 }
    )
    const pillTextAfter = ((await tplPill.textContent()) || '').trim()
    check('V6 清除筛选恢复基线+「全部模板」', hasReset && pillTextAfter.includes('全部模板'),
      'pill=' + pillTextAfter.slice(0, 12))
  } else {
    check('V5/V6（无导入的 i2i 模板，跳过）', true, 'menuItems=' + menuCount)
  }

  // V7 排序翻转
  const s0 = ((await sortPill.textContent()) || '').trim()
  await sortPill.click()
  await page.waitForTimeout(500)
  const s1 = ((await sortPill.textContent()) || '').trim()
  await sortPill.click() // 翻回最新优先，不残留状态
  check('V7 排序按钮翻转', s0.includes('最新优先') && s1.includes('最早优先'), `${s0} → ${s1}`)

  // V8 页面错误
  const realErrors = consoleErrors.filter((e) => !e.includes('favicon') && !e.includes('net::ERR'))
  check('V8 无 page error / 非预期 console error', realErrors.length === 0, realErrors.slice(0, 3).join(' ; '))
} catch (e) {
  check('EXCEPTION', false, e.message)
} finally {
  await browser.close()
}

const fails = results.filter((r) => !r.ok)
console.log('SUMMARY: ' + (results.length - fails.length) + '/' + results.length + ' passed')
process.exit(fails.length ? 1 : 0)

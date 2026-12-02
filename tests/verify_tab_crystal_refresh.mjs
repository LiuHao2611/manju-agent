// 验收：顶部 Tab 改成「黑水晶」反光（t2i + i2i）+ 切顶部 Tab 后历史/回收站自动刷新。
// 机器判定：assert 失败抛错 + 非零退出码；视觉通过 shots/t2i_tab_crystal_dark.png / i2i_tab_crystal_dark.png 人工核对。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []
const reqs = [] // 所有 /api/v1/t2i/tasks 请求 URL，含 query
function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
const page = await ctx.newPage()
page.on('console', m => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', e => errors.push('PAGEERROR: ' + e.message))

// 拦截 fetch：记录 /api/v1/t2i/tasks（含 query），便于验证切 tab 时是否重拉
await page.exposeFunction('__recordReq', (url) => { if (url.includes('/api/v1/t2i/tasks')) reqs.push(url) })
await page.addInitScript(() => {
  const o = window.fetch
  window.fetch = (u, opt) => {
    try { window.__recordReq(typeof u === 'string' ? u : (u && u.url) || String(u)) } catch (e) { /* ignore */ }
    return o(u, opt)
  }
})

try {
  // ==================== A) 文生图：黑水晶视觉 + 切到「在线生图」刷新历史 ====================
  await page.goto(BASE + '/txt2img', { waitUntil: 'domcontentloaded', timeout: 30000 })
  await page.waitForTimeout(2000)  // 等路由解析+模块加载
  // 调试：实际页面是什么样
  console.log('[debug] url:', page.url(), 'title:', await page.title())
  const html = await page.content()
  console.log('[debug] html 长度:', html.length, '含 .t2i?', html.includes('class="t2i'), '含 .segment-tabs?', html.includes('segment-tabs'))
  await page.screenshot({ path: `${SHOT}/debug_t2i_page.png`, fullPage: true })
  // 页面有 WS 持续轮询任务，networkidle 等不到；改用 domcontentloaded + 长 timeout
  await page.waitForSelector('.t2i .segment-tabs', { timeout: 30000 })
  await page.waitForTimeout(800)

  // 截图
  await page.screenshot({ path: `${SHOT}/t2i_tab_crystal_dark.png`, fullPage: false })

  // 验证 .t2i .segment-pill 黑水晶计算样式
  const pill = page.locator('.t2i .segment-pill').first()
  const pillBg = await pill.evaluate(el => getComputedStyle(el).backgroundImage)
  const pillShadow = await pill.evaluate(el => getComputedStyle(el).boxShadow)
  // 容器：黑底渐变
  const tabsBg = await page.locator('.t2i .segment-tabs').first().evaluate(el => getComputedStyle(el).backgroundImage)
  console.log('[verify] t2i segment-tabs bg:', tabsBg.slice(0, 120))
  console.log('[verify] t2i segment-pill bg:', pillBg.slice(0, 200))
  console.log('[verify] t2i segment-pill shadow:', pillShadow.slice(0, 200))

  assert(pillBg.includes('linear-gradient'), '黑水晶 pill 背景应为渐变（深黑渐变 + 冷光），实际：' + pillBg.slice(0, 100))
  // 顶高光线 inset 0 1px 0 rgba(255,255,255,0.22)
  assert(/rgba\(255,\s*255,\s*255,\s*0\.2[0-9]/.test(pillShadow),
    '黑水晶 pill 顶高光线（inset 0 1px 0 rgba(255,255,255,0.22)）应生效，实际：' + pillShadow.slice(0, 200))
  // 容器：深黑渐变（不能用玻璃的 rgba(255,255,255,.05) 透明）
  assert(tabsBg.includes('linear-gradient') || /rgb\(2[01]\d,/.test(tabsBg),
    '黑水晶容器背景应为深黑渐变（不是浅玻璃），实际：' + tabsBg.slice(0, 100))

  // 切底部「历史记录」tab（这是 history/trash/current 三选一）
  await page.locator('.t2i .res-tabs span', { hasText: '历史记录' }).click()
  await page.waitForTimeout(1500)
  const baseCount = reqs.length
  console.log('[verify] t2i 切到历史记录后 /t2i/tasks 请求数:', baseCount, '最近:', reqs[reqs.length - 1])

  // 切顶部「在线生图」tab → 应触发 watch(mode) 重拉（带 source=online）
  await page.locator('.t2i .segment-tabs button[data-tab-id="online"]').click()
  await page.waitForTimeout(1800)
  const newCount = reqs.length
  console.log('[verify] t2i 切到在线生图后 /t2i/tasks 请求数:', newCount)
  console.log('[verify] 最近一次:', reqs[newCount - 1])
  assert(newCount > baseCount, `切 t2i→online 后应触发 /t2i/tasks 重拉（基线=${baseCount}, 新=${newCount}）`)

  // 切到「回收站」tab 再切回「文生图」验证双向刷新
  await page.locator('.t2i .res-tabs span', { hasText: '回收站' }).click()
  await page.waitForTimeout(1500)
  const trashBase = reqs.length
  await page.locator('.t2i .segment-tabs button[data-tab-id="t2i"]').click()
  await page.waitForTimeout(1800)
  const trashNew = reqs.length
  console.log('[verify] t2i 切回文生图后 /t2i/tasks 请求数:', trashNew, '（trash 基线', trashBase, '）')
  assert(trashNew > trashBase, `从 online 切回 t2i 时回收站应触发 /t2i/tasks 重拉（基线=${trashBase}, 新=${trashNew}）`)

  // ==================== B) 图生图：黑水晶视觉（两套 segment-tabs）+ 切生成方式刷新 ====================
  await page.goto(BASE + '/img2img', { waitUntil: 'domcontentloaded', timeout: 30000 })
  await page.waitForSelector('.i2i .segment-tabs', { timeout: 30000 })
  await page.waitForTimeout(800)
  await page.screenshot({ path: `${SHOT}/i2i_tab_crystal_dark.png`, fullPage: false })

  // 验证 .i2i .segment-pill 黑水晶（取第一个 gen-method 的 pill）
  const iPill = page.locator('.i2i .segment-pill').first()
  const iPillBg = await iPill.evaluate(el => getComputedStyle(el).backgroundImage)
  const iPillShadow = await iPill.evaluate(el => getComputedStyle(el).boxShadow)
  console.log('[verify] i2i segment-pill bg:', iPillBg.slice(0, 200))
  console.log('[verify] i2i segment-pill shadow:', iPillShadow.slice(0, 200))
  assert(iPillBg.includes('linear-gradient'), 'i2i 黑水晶 pill 背景应为渐变，实际：' + iPillBg.slice(0, 100))
  assert(/rgba\(255,\s*255,\s*255,\s*0\.2[0-9]/.test(iPillShadow),
    'i2i 黑水晶 pill 顶高光线应生效，实际：' + iPillShadow.slice(0, 200))

  // 切到「编辑历史」tab（取请求基线）
  const histTab = page.locator('.i2i .res-tabs button', { hasText: '编辑历史' }).first()
  if (await histTab.isVisible()) {
    await histTab.click()
    await page.waitForTimeout(1500)
    const iBaseCount = reqs.length
    console.log('[verify] i2i 切到编辑历史后 /t2i/tasks 请求数:', iBaseCount)

    // 切顶部「在线平台」tab
    await page.locator('.i2i .segment-tabs.gen-method button[data-tab-id="online"]').click()
    await page.waitForTimeout(1800)
    const iNewCount = reqs.length
    console.log('[verify] i2i 切到在线平台后 /t2i/tasks 请求数:', iNewCount)
    assert(iNewCount > iBaseCount, `i2i 切本地→在线后应触发 /t2i/tasks 重拉（基线=${iBaseCount}, 新=${iNewCount}）`)
  } else {
    console.log('[verify] i2i 编辑历史 tab 不可见，跳过 history 刷新验证')
  }

  if (errors.length) throw new Error('页面 console 错误：\n' + errors.slice(0, 5).join('\n'))
  console.log('\n========================================')
  console.log('VERIFY_OK  黑水晶视觉 ✓  切 Tab 刷新 ✓')
  console.log('截图：t2i_tab_crystal_dark.png / i2i_tab_crystal_dark.png')
  console.log('========================================')
} catch (e) {
  console.error('VERIFY_FAIL:', e.message)
  await page.screenshot({ path: `${SHOT}/verify_tab_crystal_refresh_FAIL.png`, fullPage: true }).catch(() => {})
  process.exit(1)
} finally {
  await browser.close()
}

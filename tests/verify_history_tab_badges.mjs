// 验证进页面（onMounted）就预填历史/回收站角标——只取数量（count_only=1），不拉图片。
// 之前行为：点 tab 才拉 loadHistory/loadTrash，浪费 60 张图数据只为显示一个数字。
// 修复：onMounted 调 _loadCounts（count_only=true），watch(mode/genMethod) 切模式时同步刷新角标。
// 注：文生图总数字段按当前 DB image_tasks 实际 t2i_local 含图行数动态从后端拿，避免硬编码漂移。
import { chromium } from 'playwright'
const BASE = 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:7788/api/v1'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []
function assert(cond, msg) { if (!cond) throw new Error('ASSERT FAIL: ' + msg) }
const browser = await chromium.launch()
try {
  // 动态拿当前 t2i_local 含图行数（取代硬编码 22）
  const r = await fetch(`${API}/t2i/tasks?type=t2i_local&count_only=1`)
  const j = await r.json()
  const t2iTotal = String((j.data && j.data.pagination && j.data.pagination.total) || 0)
  console.log('后端 t2i_local 含图总数 =', t2iTotal)

  // ========== 1) 文生图：进页面不点 tab，「历史记录」tab 应显示当前总数 ==========
  const ctx1 = await browser.newContext({ viewport: { width: 1280, height: 720 }, ignoreHTTPCache: true })
  const p1 = await ctx1.newPage()
  p1.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
  p1.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))
  // 监听 count_only 请求（确认前端确实调了 count_only=1）
  const cntReqs1 = []
  p1.on('request', (r) => { if (r.url().includes('count_only=1')) cntReqs1.push(r.url()) })
  await p1.goto(BASE + '/txt2img', { waitUntil: 'networkidle' })
  await p1.waitForTimeout(2000)
  // t2i tab 是 <span>，small 直接显示数字（无括号）
  const t2iTab = p1.locator('.res-tabs > span', { hasText: '历史记录' }).first()
  const t2iSmall = t2iTab.locator('small').first()
  await t2iSmall.waitFor({ state: 'visible', timeout: 5000 })
  const t2iTxt = (await t2iSmall.innerText()).trim()
  console.log('文生图 进页面 不点 tab，历史记录角标:', t2iTxt, `（期望 ${t2iTotal}）`)
  assert(t2iTxt === t2iTotal, `文生图角标应为 ${t2iTotal}，实际 ${t2iTxt}（onMounted 必须预填）`)
  console.log('  count_only 请求数:', cntReqs1.length, '（onMounted 预取 = 2 次：history + trash）')
  assert(cntReqs1.length >= 2, `onMounted 应至少发 2 次 count_only 请求（历史+回收站），实际 ${cntReqs1.length}`)
  await p1.screenshot({ path: SHOT + '/tab_badge_t2i.png' })
  await ctx1.close()

  // ========== 2) 图生图 默认 mode='img2img'（DB 无任务）→ 无角标 ==========
  const ctx2 = await browser.newContext({ viewport: { width: 1280, height: 720 }, ignoreHTTPCache: true })
  // 显式注入 mode=img2img，避免上次访问遗留的 mode 污染
  await ctx2.addInitScript(() => { localStorage.setItem('wn_i2i_mode', JSON.stringify({ mode: 'img2img' })) })
  const p2 = await ctx2.newPage()
  p2.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
  p2.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))
  const cntReqs2 = []
  p2.on('request', (r) => { if (r.url().includes('count_only=1')) cntReqs2.push(r.url()) })
  await p2.goto(BASE + '/img2img', { waitUntil: 'networkidle' })
  await p2.waitForTimeout(2000)
  // i2i tab 是 <button>，small 内容是 "(N)" 带括号
  const i2iTab0 = p2.locator('.res-tabs > button', { hasText: /编辑历史/ }).first()
  // mode='img2img' 时 total=0 → v-if="historyTotal" 为 0 不渲染 small
  const smallCount0 = await i2iTab0.locator('small').count()
  console.log('图生图 mode=img2img 默认 角标 small 数:', smallCount0, '（应为 0：v-if="historyTotal"）')
  assert(smallCount0 === 0, `mode=img2img 应无历史角标（total=0），实际 ${smallCount0} 个 small`)
  console.log('  count_only 请求数:', cntReqs2.length)

  // ========== 3) 切到「高清放大」→ 角标变 (2) ==========
  // 用 addInitScript 改 mode 不行（注入时机已过），改用 click 切 mode
  const upscaleBtn = p2.locator('button, span').filter({ hasText: /^高清放大$/ }).first()
  await upscaleBtn.click({ force: true })
  await p2.waitForTimeout(2000)
  const i2iTabUp = p2.locator('.res-tabs > button', { hasText: /编辑历史/ }).first()
  const i2iSmall = i2iTabUp.locator('small').first()
  await i2iSmall.waitFor({ state: 'visible', timeout: 5000 })
  const i2iTxt = (await i2iSmall.innerText()).trim()
  const i2iNum = Number(String(i2iTxt).replace(/[^\d]/g, ''))
  console.log('图生图 切高清放大后 角标:', i2iTxt, '→ 数字:', i2iNum, '（期望 2）')
  assert(i2iNum === 2, `upscale 角标应为 2，实际 ${i2iNum}`)
  await p2.screenshot({ path: SHOT + '/tab_badge_i2i_upscale.png' })
  await ctx2.close()

  // ========== 4) 图生图 切回「扩图」（DB 无任务）→ 角标消失 ==========
  const ctx3 = await browser.newContext({ viewport: { width: 1280, height: 720 }, ignoreHTTPCache: true })
  await ctx3.addInitScript(() => { localStorage.setItem('wn_i2i_mode', JSON.stringify({ mode: 'outpaint' })) })
  const p3 = await ctx3.newPage()
  p3.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))
  await p3.goto(BASE + '/img2img', { waitUntil: 'networkidle' })
  await p3.waitForTimeout(2000)
  const i2iTabOp = p3.locator('.res-tabs > button', { hasText: /编辑历史/ }).first()
  const smallCountOp = await i2iTabOp.locator('small').count()
  console.log('图生图 mode=outpaint 角标 small 数:', smallCountOp, '（DB 无 i2i_outpaint 任务，期望 0）')
  assert(smallCountOp === 0, `mode=outpaint 应无历史角标（total=0），实际 ${smallCountOp}`)
  await ctx3.close()

  console.log('TAB_BADGES_OK')
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await browser.close()
  process.exit(1)
}
await browser.close()
process.exit(0)
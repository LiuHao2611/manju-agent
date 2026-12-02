// 验收：设置页「资源消耗」配置（5090 标定主机 + 电费单价）关联到首页「本地资源消耗」报表。
// 判定方式：Playwright 真实 UI 改动并保存 → 后端端点返回值随之变化 → 首页报表文案随之变化；finally 还原默认。
// 前置：后端 7788 + 前端 8099 已启动（npm run build 已产出新 frontend/dist）。
import { chromium, request } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const API = '/api/v1/home/resource-calls'
const near = (a, b, tol = 0.02) => Math.abs(Number(a) - Number(b)) <= tol
let passed = 0
function assert(cond, msg) {
  if (!cond) throw new Error('ASSERT FAIL: ' + msg)
  passed++
  console.log('  ok:', msg)
}

// 通过 UI 把「电费单价」改成 price 并保存（在设置页 资源消耗 tab）
async function setElecPrice(page, price) {
  await page.goto(BASE + '/settings', { waitUntil: 'networkidle' })
  await page.locator('.el-tabs__item', { hasText: '资源消耗' }).click()
  await page.locator('.res-energy').waitFor({ state: 'visible' })
  const inp = page.locator('.res-energy .re-grid .el-input-number').nth(0).locator('input')
  await inp.fill(String(price))
  await inp.blur()
  await page.waitForTimeout(150)
  const shown = await inp.inputValue()
  assert(shown === String(price) || shown === Number(price).toFixed(2),
    `设置页电价输入显示 ${price}（实际 ${shown}）`)
  const [resp] = await Promise.all([
    page.waitForResponse(r => r.url().includes('/api/v1/settings') && r.request().method() === 'PATCH', { timeout: 15000 }),
    page.locator('button:has-text("保存设置")').click(),
  ])
  assert(resp.status() === 200, `保存设置 PATCH 200（实际 ${resp.status()}）`)
  await page.waitForTimeout(400)
}

const browser = await chromium.launch()
const ctx = await browser.newContext({ baseURL: BASE, ignoreHTTPCache: true })
const page = await ctx.newPage()
const rc = await request.newContext({ baseURL: BASE })

try {
  // 0. 基线：确认默认电价 0.6（改造前口径不变）
  const baseRes = await rc.get(`${API}?range=7d`)
  const baseJson = await baseRes.json()
  const baseRef = baseJson.data.reference
  assert(baseRef.elec_price === 0.6, `基准电价默认 0.6（实际 ${baseRef.elec_price}）`)
  assert(baseRef.host_power_w === 775.0, `基准整机功率默认 775W（实际 ${baseRef.host_power_w}）`)
  assert(Array.isArray(baseRef.parts) && baseRef.parts.length === 8, `基准 8 部件（实际 ${baseRef.parts && baseRef.parts.length}）`)

  // 1. 设置页改电价 → 保存
  console.log('[1] 设置页 资源消耗：电费单价改为 1.25 并保存')
  await setElecPrice(page, 1.25)

  // 2. 后端端点关联交易报表随之变化（关联首页报表的核心证据）
  console.log('[2] 端点 /home/resource-calls 读取保存后的配置')
  const res = await rc.get(`${API}?range=7d`)
  const j = await res.json()
  const ref = j.data.reference
  assert(ref.elec_price === 1.25, `端点 reference.elec_price === 1.25（实际 ${ref.elec_price}）`)
  assert(j.data.compare.elec_price === 1.25, `端点 compare.elec_price === 1.25（实际 ${j.data.compare.elec_price}）`)
  assert(ref.host_power_w === 775.0, `整机功率仍为 775W（不受电价影响，实际 ${ref.host_power_w}）`)
  // 电价翻倍 → 同电量下电费翻倍：取某任务的 power_yuan 对比基线（用 7d 首任务）
  const tBase = baseJson.data.compare.tasks[0]
  const tNew = j.data.compare.tasks[0]
  if (tBase && tNew && tBase.local.wh_total > 0) {
    const ratio = tNew.local.power_yuan / tBase.local.power_yuan
    assert(near(ratio, 1.25 / 0.6, 0.05), `本机电费随电价比例变化（${tBase.local.power_yuan.toFixed(4)} → ${tNew.local.power_yuan.toFixed(4)}）`)
  }

  // 3. 首页报表 DOM 文案随之变化
  console.log('[3] 首页「本地资源消耗」报表文案联动')
  await page.goto(BASE + '/', { waitUntil: 'networkidle' })
  await page.locator('.resource-card').first().waitFor({ state: 'visible', timeout: 15000 })
  const note = await page.locator('.rc-cmp-note').first().innerText()
  assert(note.includes('1.25'), `首页报表注脚显示电价 1.25（实际片段：${note.slice(0, 60)}…）`)

  console.log(`\nSETTINGS_RESOURCE_HOST_OK：${passed} 条断言全部通过`)
} catch (e) {
  console.error('\nSETTINGS_RESOURCE_HOST_FAIL：', e.message)
  process.exitCode = 1
} finally {
  // 还原默认电价 0.6，保证后续 159 断言测试与线上口径一致
  try {
    await setElecPrice(page, 0.6)
    const chk = await rc.get(`${API}?range=7d`)
    const cr = (await chk.json()).data.reference
    if (cr.elec_price !== 0.6) console.warn('  warn: 还原后端点电价仍为', cr.elec_price)
    else console.log('  ok: 已还原默认电价 0.6')
  } catch (e2) {
    console.warn('  warn: 还原默认电价失败（需手动检查 settings 表 resourceEnergy）：', e2.message)
  }
  await browser.close()
}

// 验收：首页「本地资源消耗」新增 5090 当量头条（以 5090 为计量单位评估本地主机效率）。
// 判定：Playwright 真实 UI + 端点数据双重校验，断言失败非零退出。
//   5090 当量 N = 本周期全部任务在 5090 标机上的总耗时(ref.duration_s) ÷ 本机实际总耗时(local.duration_s)
//   随区间(今日/近7日/月/年)切换，头条数字与端点一致。
import { chromium, request } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const API = '/api/v1/home/resource-calls'
let passed = 0
function assert(cond, msg) {
  if (!cond) throw new Error('ASSERT FAIL: ' + msg)
  passed++
  console.log('  ok:', msg)
}
const fmtN = (n) => (n >= 10 ? n.toFixed(1) : n.toFixed(2))

const browser = await chromium.launch()
const ctx = await browser.newContext({ baseURL: BASE, ignoreHTTPCache: true })
const page = await ctx.newPage()
const rc = await request.newContext({ baseURL: BASE })

try {
  console.log('[1] 头条元素存在')
  await page.goto(BASE + '/', { waitUntil: 'networkidle' })
  await page.locator('.resource-card').first().waitFor({ state: 'visible', timeout: 15000 })
  await page.locator('.rc-equiv-hero').waitFor({ state: 'visible' })
  assert(true, '5090 当量头条 .rc-equiv-hero 渲染')

  const ranges = [
    { key: 'today', btn: '今日' },
    { key: '7d', btn: '近7日' },
    { key: 'month', btn: '月' },
    { key: 'year', btn: '年' },
  ]
  for (const r of ranges) {
    console.log(`[2] 区间=${r.key}`)
    const [resp] = await Promise.all([
      page.waitForResponse((res) => res.url().includes('/api/v1/home/resource-calls?range=' + r.key) && res.status() === 200, { timeout: 15000 }),
      page.locator('.rc-head-right .el-radio-button', { hasText: r.btn }).click(),
    ])
    const j = await resp.json()
    const cmp = j.data.compare
    const L = Number(cmp.local.duration_s || 0)
    const R = Number(cmp.ref.duration_s || 0)
    // 等待 DOM 头条刷新
    await page.waitForTimeout(300)
    const numTxt = (await page.locator('.rc-equiv-num').innerText()).trim().replace(/^≈\s*/, '')
    const subTxt = (await page.locator('.rc-equiv-sub').innerText()).trim()

    if (L <= 0 || R <= 0) {
      assert(numTxt === '—', `区间=${r.key} 无耗时数据 → 头条显示 '—'（实际 ${numTxt}）`)
    } else {
      const expect = fmtN(R / L)
      assert(numTxt === expect, `区间=${r.key} 头条数字=${expect}（实际 ${numTxt}，R=${R.toFixed(1)} L=${L.toFixed(1)}）`)
      const pct = Math.round((R / L) * 100)
      assert(subTxt.includes(String(pct)), `区间=${r.key} 副文含效率百分比 ${pct}%（实际片段：${subTxt.slice(0, 50)}…）`)
    }
    assert(subTxt.includes('5090·小时'), `区间=${r.key} 副文含「5090·小时」计量（实际片段：${subTxt.slice(0, 60)}…）`)
  }
  console.log(`\nHOME_GPU_EQUIV_OK：${passed} 条断言全部通过`)
} catch (e) {
  console.error('\nHOME_GPU_EQUIV_FAIL：', e.message)
  process.exitCode = 1
} finally {
  await browser.close()
}

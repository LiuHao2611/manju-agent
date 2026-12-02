// 验收：首页「本地资源消耗」卡 —— 本机 vs 一台完整 5090 标准主机 · 逐任务对比  2026-09-16
// 判定方式：真实后端数据驱动 + Playwright 真实 UI 断言，任何失败非零退出。
// 前置：后端 7788 + 前端 8099 已启动。
// 口径（详见 server/resource_energy.py）：区间内每个真实执行过（含失败）的任务，拿本机的
//   耗时/电量/硬件损耗/成本，与「完整 5090 标准主机（显卡+CPU+内存条+硬盘+主板+电源+散热+机箱）」
//   执行同一任务的同样四项逐一对比；选定档位就比该档位（当天比当天、7 天比 7 天、年月同理）。
// 依赖类名（勿改名）：.resource-card / .rc-total / .rc-svg
import { chromium, request } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const API = '/api/v1/home/resource-calls'
let passed = 0
function assert(cond, msg) {
  if (!cond) throw new Error('ASSERT FAIL: ' + msg)
  passed++
  console.log('  ok:', msg)
}
const near = (a, b, tol = 0.02) => Math.abs(Number(a) - Number(b)) <= tol

// key=后端参数 | unit=分桶单位 | len=桶数 | btn=按钮文案 | totalText=统计文案
const RANGES = [
  { key: 'today', unit: 'hour', len: 24, btn: '今日', totalText: '今日累计' },
  { key: '7d', unit: 'day', len: 7, btn: '近7日', totalText: '近7日累计' },
  { key: 'month', unit: 'day', len: 30, btn: '月', totalText: '近30日累计' },
  { key: 'year', unit: 'month', len: 12, btn: '年', totalText: '近12月累计' },
]

const rc = await request.newContext({ baseURL: BASE })
const apiData = {}

// ============ 1. 后端端点契约（本机 vs 5090 标准主机 逐任务对比） ============
console.log('[1] 后端 /home/resource-calls 契约')
for (const r of RANGES) {
  const res = await rc.get(`${API}?range=${r.key}`)
  assert(res.status() === 200, `range=${r.key} HTTP 200（实际 ${res.status()}）`)
  const j = await res.json()
  assert(j.code === 0, `range=${r.key} envelope.code === 0`)
  const d = j.data
  apiData[r.key] = d
  assert(d.range === r.key, `range=${r.key} 回显正确`)
  assert(d.unit === r.unit, `range=${r.key} unit=${r.unit}（实际 ${d.unit}）`)
  assert(Array.isArray(d.series) && d.series.length === r.len,
    `range=${r.key} series 桶数=${r.len}（实际 ${d.series && d.series.length}）`)
  assert(d.series.every((s) => typeof s.date === 'string' && s.date.length > 0
    && typeof s.value === 'number' && s.value >= 0
    && typeof s.ref_value === 'number' && s.ref_value >= 0
    && typeof s.wh === 'number' && s.wh >= 0
    && typeof s.ref_wh === 'number' && s.ref_wh >= 0
    && Number.isInteger(s.count) && s.count >= 0),
    `range=${r.key} 每项为 {date, value(本机kWh), ref_value(5090kWh), wh, ref_wh, count}`)
  const e = d.energy
  assert(e && typeof e.total_wh === 'number' && e.total_wh >= 0, `range=${r.key} energy.total_wh 存在`)
  assert(near(e.wh_gpu + e.wh_cpu + e.wh_ram, e.total_wh, 0.05),
    `range=${r.key} 三分量之和 = 总电量（${e.wh_gpu}+${e.wh_cpu}+${e.wh_ram} vs ${e.total_wh}）`)
  const sumWh = d.series.reduce((a, s) => a + s.wh, 0)
  assert(near(sumWh, e.total_wh, 0.1), `range=${r.key} series 桶内本机电量合计 ≈ 总电量（${sumWh.toFixed(2)} vs ${e.total_wh}）`)
  const cmp = d.compare
  assert(cmp && Number.isInteger(cmp.local.tasks) && cmp.local.tasks >= 0, `range=${r.key} compare.local.tasks 存在`)
  assert(cmp.local.tasks === cmp.ref.tasks, `range=${r.key} 双侧任务数一致（${cmp.local.tasks} vs ${cmp.ref.tasks}）`)
  assert(cmp.local.duration_s > cmp.ref.duration_s, `range=${r.key} 5090 主机总耗时更短（本机${cmp.local.duration_s.toFixed(0)}s vs 5090 ${cmp.ref.duration_s.toFixed(0)}s）`)
  assert(cmp.delta.duration_factor > 1, `range=${r.key} 加速比 > 1（${cmp.delta.duration_factor}）`)
  assert(cmp.delta.duration_s > 0 && cmp.delta.cost_yuan !== 0, `range=${r.key} 差值含省下耗时与成本差`)
  // 双侧四项金额自洽：cost = wear + power
  for (const side of ['local', 'ref']) {
    const s = cmp[side]
    assert(near(s.cost_yuan, s.wear_yuan + s.power_yuan, 0.02),
      `range=${r.key} ${side} 成本 = 损耗 + 电费（${s.cost_yuan} vs ${s.wear_yuan}+${s.power_yuan}）`)
  }
  // 桶内 5090 侧电量合计 ≈ compare.ref.wh_total
  const sumRefWh = d.series.reduce((a, s) => a + s.ref_wh, 0)
  assert(near(sumRefWh, cmp.ref.wh_total, 0.1), `range=${r.key} series 桶内 5090 电量合计 ≈ ref.wh_total（${sumRefWh.toFixed(2)} vs ${cmp.ref.wh_total}）`)
  const sumCount = d.series.reduce((a, s) => a + s.count, 0)
  assert(sumCount <= d.total, `range=${r.key} 桶内次数合计(${sumCount}) ≤ 调用次数(${d.total})`)
  assert(Number.isInteger(e.sampled_tasks) && Number.isInteger(e.estimated_tasks)
    && e.sampled_tasks + e.estimated_tasks <= d.total,
    `range=${r.key} 已采样/${e.sampled_tasks} + 估算/${e.estimated_tasks} ≤ 总调用`)
  // 5090 标准主机 = 完整主机（8 部件）
  const ref = d.reference
  assert(ref && ref.host_power_w === 775, `range=${r.key} 5090 基准满配功率 775W（实际 ${ref && ref.host_power_w}）`)
  assert(ref.gpu_tgp_w === 575 && ref.cpu_pl_w === 125 && ref.misc_w === 75,
    `range=${r.key} 基准构成 GPU 575 + CPU 125 + 其他 75`)
  assert(typeof ref.local_gpu === 'string' && ref.local_gpu.length > 0, `range=${r.key} 回显本机显卡（${ref.local_gpu}）`)
  assert(Array.isArray(ref.parts) && ref.parts.length === 8, `range=${r.key} 5090 对标整机含 8 个部件（实际 ${ref.parts && ref.parts.length}）`)
  assert(ref.parts.some((p) => p.kind === 'gpu') && ref.parts.some((p) => p.kind === 'cpu')
    && ref.parts.some((p) => p.kind === 'ram') && ref.parts.some((p) => p.kind === 'disk')
    && ref.parts.some((p) => p.kind === 'board') && ref.parts.some((p) => p.kind === 'psu')
    && ref.parts.some((p) => p.kind === 'cool') && ref.parts.some((p) => p.kind === 'case'),
    `range=${r.key} 部件含 显卡/CPU/内存条/硬盘/主板/电源/散热/机箱`)
  assert(typeof ref.elec_price === 'number' && ref.elec_price > 0, `range=${r.key} 电价可配置（元/kWh）`)
}
{
  const res = await rc.get(`${API}?range=bogus`)
  const d = (await res.json()).data
  assert(d.range === '7d' && d.series.length === 7, '非法 range 回退 7d（防御）')
}

// ============ 2. UI 渲染与数据一致 ============
console.log('[2] 首页 UI 渲染（本机 vs 5090 标准主机 对比矩阵 + 双线 + 逐任务弹窗）')
const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPCache: true })
const page = await ctx.newPage()
const pageErrors = []
const consoleErrors = []
page.on('pageerror', (e) => pageErrors.push(e.message))
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()) })

const readKwh = async () => Number((await page.textContent('.resource-card .rc-total b')).trim())
// X 轴标签自 2026-09-17 起移出 SVG（HTML 定位，避免 preserveAspectRatio=none 拉伸文字）
const readLabels = () => page.locator('.resource-card .rc-xlab').allTextContents()
const pathDs = () => page.locator('.resource-card svg path')
  .evaluateAll((els) => els.map((e) => e.getAttribute('d') || ''))
const countL = (d) => (d.match(/L/g) || []).length

try {
  await page.goto(BASE + '/', { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('.resource-card', { timeout: 15000 })
  await page.waitForFunction((kwh) => {
    const el = document.querySelector('.resource-card .rc-total b')
    return el && Math.abs(Number(el.textContent.trim()) - kwh) <= 0.02
  }, apiData['7d'].energy.total_kwh, { timeout: 30000 })

  // 2.1 卡片结构：标题 + 对比维度标注 + 曲线 + 档按钮
  const title = (await page.textContent('.resource-card h3')).trim()
  assert(title.includes('本地资源消耗'), `卡片标题含「本地资源消耗」（实际「${title}」）`)
  assert(title.includes('5090'), '标题标注对标 5090 标准主机')
  assert(await page.locator('.resource-card svg').count() === 1, '电量曲线 SVG 已渲染')
  for (const r of RANGES) {
    assert(await page.locator(`.resource-card .el-radio-button:has-text("${r.btn}")`).count() >= 1,
      `存在「${r.btn}」档按钮`)
  }

  // 2.2 默认 7d：对比矩阵 + 结论 + 双线 + X 轴 与后端一致
  const exp7 = apiData['7d']
  assert(near(await readKwh(), exp7.energy.total_kwh),
    `默认 7d 电量=${exp7.energy.total_kwh} kWh（实际 ${await readKwh()}）`)

  // 对比矩阵：8 指标行 × 3 列（指标/本机/5090）
  const cmpRows = await page.locator('.resource-card .rc-cmp-row').count()
  assert(cmpRows === 8, `对比矩阵 8 行指标（实际 ${cmpRows}）`)
  const headCells = await page.locator('.resource-card .rc-cmp-head > *').allTextContents()
  assert(headCells.some((t) => t.includes('指标')) && headCells.some((t) => t.includes('5090')),
    '矩阵表头含 指标 / 5090 列')

  // 结论卡：更快 ×N + 省钱
  const verdict = (await page.textContent('.resource-card .rc-verdict')).replace(/\s+/g, '')
  assert(verdict.includes('×') && verdict.includes('更快'), `结论卡显示加速倍数（${verdict.slice(0, 40)}）`)
  assert(verdict.includes('省'), '结论卡显示「省」耗时/成本')

  // 双线：面积 + 本机折线 + 5090 折线
  let ds = await pathDs()
  assert(ds.length === 3, `SVG 含 面积+本机折线+5090折线 三条 path（实际 ${ds.length}）`)
  assert(ds[1].startsWith('M') && countL(ds[1]) === exp7.series.length - 1,
    `本机折线点数 = 数据点-1（${exp7.series.length - 1}，实际 ${countL(ds[1])}）`)
  assert(ds[2].startsWith('M') && countL(ds[2]) === exp7.series.length - 1,
    `5090 折线点数 = 数据点-1（${exp7.series.length - 1}，实际 ${countL(ds[2])}）`)
  let labs = await readLabels()
  assert(labs.length > 0 && labs[0] === exp7.series[0].date,
    `X 轴首标签 = ${exp7.series[0].date}（实际 ${labs[0]}）`)
  assert(labs.every((l) => exp7.series.some((s) => s.date === l)),
    'X 轴标签全部来自后端 series（无错位/编造）')
  const totalTxt = await page.textContent('.resource-card .rc-total')
  assert(/近7日累计/.test(totalTxt), '默认统计文案含「近7日累计」')
  assert((await page.textContent('.resource-card .rc-sub')).includes(`${exp7.total} 次调用`),
    `副指标显示调用次数 = ${exp7.total}`)

  // 能耗构成三分量
  const bd = await page.locator('.resource-card .rc-bd-item').allTextContents()
  assert(bd.length === 3 && bd.some((t) => t.includes('显卡')) && bd.some((t) => t.includes('CPU'))
    && bd.some((t) => t.includes('内存')), `能耗构成三分量齐全（${bd.join(' / ')}）`)
  assert(bd.some((t) => t.includes((exp7.energy.wh_gpu / 1000).toFixed(2))), '显卡分量与后端一致')
  // 双线图例
  assert(await page.locator('.resource-card .rc-legend2').count() === 1, '双线图例存在')

  // 2.3 逐任务对比弹窗
  assert(await page.locator('.resource-card .rc-detail-btn').count() === 1, '「逐任务对比」按钮存在')
  const btnTxt = await page.textContent('.resource-card .rc-detail-btn')
  assert(btnTxt.includes(String(exp7.compare.tasks_total)), `按钮标注任务总数 = ${exp7.compare.tasks_total}`)
  await page.click('.resource-card .rc-detail-btn')
  await page.waitForSelector('.rc-dialog', { state: 'visible', timeout: 10000 })
  const note = (await page.textContent('.rc-dialog .rcd-note')).replace(/\s+/g, '')
  assert(note.includes(String(exp7.compare.tasks_total)), `弹窗注明总任务数 = ${exp7.compare.tasks_total}`)
  assert(note.includes(String(exp7.compare.tasks_shown)), `弹窗注明显示条数 = ${exp7.compare.tasks_shown}`)
  const hdr = await page.locator('.rc-dialog .rcd-table th').allTextContents()
  assert(hdr.some((t) => t.includes('本机')) && hdr.some((t) => t.includes('5090')), '弹窗表头含 本机/5090 对比列')
  const rowCount = await page.locator('.rc-dialog .rcd-table tbody tr').count()
  assert(rowCount === exp7.compare.tasks_shown, `弹窗明细行数 = ${exp7.compare.tasks_shown}（实际 ${rowCount}）`)
  await page.keyboard.press('Escape')
  await page.waitForSelector('.rc-dialog', { state: 'hidden', timeout: 10000 })

  // 2.4 逐档切换（今日 / 月 / 年 / 回到近7日）
  const order = [RANGES[0], RANGES[2], RANGES[3], RANGES[1]]
  for (const r of order) {
    const exp = apiData[r.key]
    const [resp] = await Promise.all([
      page.waitForResponse((x) => x.url().includes(`/home/resource-calls?range=${r.key}`)
        && x.status() === 200, { timeout: 20000 }),
      page.click(`.resource-card .el-radio-button:has-text("${r.btn}")`),
    ])
    assert(!!resp, `切到「${r.btn}」触发真实请求`)
    await page.waitForFunction((kwh) => {
      const el = document.querySelector('.resource-card .rc-total b')
      return el && Math.abs(Number(el.textContent.trim()) - kwh) <= 0.02
    }, exp.energy.total_kwh, { timeout: 20000 })
    assert(near(await readKwh(), exp.energy.total_kwh),
      `「${r.btn}」电量=${exp.energy.total_kwh} kWh（实际 ${await readKwh()}）`)
    const d2 = await pathDs()
    assert(countL(d2[1]) === exp.series.length - 1 && countL(d2[2]) === exp.series.length - 1,
      `「${r.btn}」双线点数=${exp.series.length - 1}`)
    const rl = await readLabels()
    assert(rl[0] === exp.series[0].date, `「${r.btn}」X 轴首标签=${exp.series[0].date}（实际 ${rl[0]}）`)
    assert(rl.every((l) => exp.series.some((s) => s.date === l)), `「${r.btn}」X 轴标签全部来自后端 series`)
    assert((await page.textContent('.resource-card .rc-total')).includes(r.totalText),
      `「${r.btn}」统计文案更新为「${r.totalText}」`)
    // 矩阵行数稳定为 8
    assert(await page.locator('.resource-card .rc-cmp-row').count() === 8, `「${r.btn}」矩阵仍为 8 行`)
  }

  // 2.5 无前端异常
  const realConsoleErrors = consoleErrors
    .filter((t) => !/favicon|Failed to load resource|net::ERR/i.test(t))
  assert(pageErrors.length === 0, `无页面异常（${pageErrors.slice(0, 2).join(' | ')}）`)
  assert(realConsoleErrors.length === 0,
    `无控制台错误（${realConsoleErrors.slice(0, 2).join(' | ')}）`)
} finally {
  await browser.close()
  await rc.dispose()
}

console.log(`\nHOME_RESOURCE_ENERGY_OK：${passed} 条断言全部通过`)
process.exit(0)

// 文生图「历史记录」加载性能回归（2026-09-25）
//
// 背景：用户反馈 t2i 页面历史记录加载慢。定位到 routers._find_image_path() 对
// 列表里每张图各调一次 comfy_env.get_comfy_output_dir() → get_comfy_root()，
// 后者每次新开 SQLite 连接查 settings('comfy.root')（实测冷查 ~196ms），
// 一页 40 条 = 几十次连接。修法：加 3s TTL 缓存 + 设置保存即失效。
//
// 本脚本锁定两件事（性能 + 正确性）：
//   1) 性能：count_only 角标 与 size=40 列表接口 P95 耗时低于阈值；
//   2) 正确性：缓存不得破坏图片路径解析——列表里每条 item 的 url 都要
//      能真正取回图片（200），否则就是缓存返回了错路径。
//
// 只读：不发任何生成请求，不调用任何模型，不改 DB。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:7788/api/v1'
const SHOT = 'D:/AI/manju_agent/shots'

// 阈值（秒）：实测 count_only≈0.2~0.5s、列表≈0.25~0.35s，留 3 倍余量抗抖动
const LIMIT_COUNT_ONLY = 1.5
const LIMIT_LIST = 2.0
const SAMPLES = 5

const fails = []
function assert(cond, msg) { if (!cond) { fails.push(msg); console.log('FAIL | ' + msg) } else console.log('PASS | ' + msg) }

// --- 工具：无头取 JSON（绕过 HTTP_PROXY，避免代理噪声污染计时） ---
async function getJson(url) {
  const r = await fetch(url)
  if (!r.ok) throw new Error(`GET ${url} -> HTTP ${r.status}`)
  return r.json()
}
async function timed(fn) {
  const t0 = performance.now()
  const v = await fn()
  return { ms: performance.now() - t0, v }
}
const p95 = (arr) => { const s = [...arr].sort((a, b) => a - b); return s[Math.min(s.length - 1, Math.ceil(0.95 * s.length) - 1)] }

console.log('=== 1) 后端可用性 ===')
const health = await getJson(`${API}/projects`).catch(() => null)
assert(!!health, `后端 ${API} 可连通（若 FAIL 请先启动后端服务）`)
if (!health) { console.log('\n[ABORT] 后端不可用，终止'); process.exit(1) }

console.log('\n=== 2) 历史列表性能（size=40，取样 ' + SAMPLES + ' 次） ===')
// 预热：后端刚重启时首个请求要建连接 / 加载模块（实测可达 2.6s），不计入采样，
// 否则 P95 被冷启动污染 → 每次重启后第一次跑测试都会误报 FAIL。
await getJson(`${API}/t2i/tasks?type=t2i_local&count_only=1`)
await getJson(`${API}/t2i/tasks?type=t2i_local&size=40`)
const listTimes = [], countTimes = []
let listPayload = null
for (let i = 0; i < SAMPLES; i++) {
  const r1 = await timed(() => getJson(`${API}/t2i/tasks?type=t2i_local&count_only=1`))
  countTimes.push(r1.ms)
  const r2 = await timed(() => getJson(`${API}/t2i/tasks?type=t2i_local&size=40&page=1`))
  listTimes.push(r2.ms)
  if (!listPayload) listPayload = r2.v
  console.log(`  #${i + 1}  count_only=${r1.ms.toFixed(0)}ms   列表=${r2.ms.toFixed(0)}ms   total=${r1.v?.data?.pagination?.total ?? '?'}`)
}
const listP95 = p95(listTimes)
const countP95 = p95(countTimes)
console.log(`  列表 P95 = ${listP95.toFixed(0)}ms（阈值 ${LIMIT_LIST * 1000}ms）`)
console.log(`  角标 P95 = ${countP95.toFixed(0)}ms（阈值 ${LIMIT_COUNT_ONLY * 1000}ms）`)
assert(listP95 < LIMIT_LIST * 1000, `历史列表 P95 ${listP95.toFixed(0)}ms < ${LIMIT_LIST * 1000}ms`)
assert(countP95 < LIMIT_COUNT_ONLY * 1000, `角标 count_only P95 ${countP95.toFixed(0)}ms < ${LIMIT_COUNT_ONLY * 1000}ms`)

console.log('\n=== 3) 分页语义（缓存不得影响分页正确性） ===')
const items = listPayload?.data?.items ?? []
console.log(`  首页返回条数 = ${items.length}`)
assert(items.length > 0, '首页应返回非空列表')
assert(items.length <= 40, `首页不得超过 size=40（实际 ${items.length}）`)
assert(!!listPayload?.data?.pagination?.total, 'pagination.total 应存在')

console.log('\n=== 4) 正确性：图片路径解析未被缓存破坏 ===')
// 抽样验证前 12 条的图片 url 能真正取回（缓存若返回错路径，这里会 404/500）
// 注：/file 只注册 GET（server/main.py @app.get("/file")），HEAD 会 501；
// 且为免整图下载，用 Range 只取首字节。
const sample = items.slice(0, 12)
let okImg = 0, badUrl = []
for (const it of sample) {
  const imgs = it?.images ?? []
  const u = imgs[0]?.url || imgs[0]?.preview || null
  if (!u) { badUrl.push(`${it.task_id ?? '?'}: 无 url`); continue }
  const abs = u.startsWith('http') ? u : new URL(u, BASE).toString()
  try {
    const r = await fetch(abs, { headers: { Range: 'bytes=0-0' } })
    if (r.ok || r.status === 206) okImg++; else badUrl.push(`${it.task_id}: ${r.status}`)
  } catch (e) { badUrl.push(`${it.task_id}: ${e.message}`) }
}
console.log(`  抽样 ${sample.length} 条，图片可访问 ${okImg} 条` + (badUrl.length ? `，异常: ${badUrl.join(' | ')}` : ''))
assert(badUrl.length === 0, `所有抽样图片应可访问 200（异常: ${badUrl.join(' | ')}）`)
assert(okImg >= Math.min(8, sample.length), `可访问图片数应 ≥ ${Math.min(8, sample.length)}（实际 ${okImg}）`)

console.log('\n=== 5) count_only 带宽优化仍然成立 ===')
assert((listPayload?.data?.items ?? []).length > 0, '非 count_only 应返回 items')
const countOnlyPayload = await getJson(`${API}/t2i/tasks?type=t2i_local&count_only=1`)
assert((countOnlyPayload?.data?.items ?? []).length === 0, 'count_only=1 应返空 items（只取数量，省带宽）')

// --- 浏览器端：历史 tab 打开耗时（端到端，含前端渲染） ---
console.log('\n=== 6) 浏览器端到端：历史 tab 渲染耗时 ===')
const browser = await chromium.launch()
try {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, ignoreHTTPCache: true })
  const page = await ctx.newPage()
  const errs = []
  page.on('pageerror', (e) => errs.push('PAGEERROR: ' + e.message))
  page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errs.push(m.text()) })

  const t0 = performance.now()
  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle' })
  await page.waitForTimeout(1500)
  const histTab = page.locator('.res-tabs > span', { hasText: '历史记录' }).first()
  await histTab.waitFor({ state: 'visible', timeout: 10000 })
  const tabMs = performance.now() - t0
  console.log(`  历史 tab 可见耗时 = ${tabMs.toFixed(0)}ms`)
  assert(tabMs < 12000, `历史 tab 应在 12s 内可见（实际 ${tabMs.toFixed(0)}ms）`)

  // 点开历史记录，确认列表面板出得来
  await histTab.click()

  // 历史网格缩略图（2026-09-26）：此前网格 <img src> 直指原图（avg 5.2MB/张，
  // 一页 40 张 = 201.6MB，是「进页面空格子一片」的根因）。锁两件事：
  //   1) 格子必须真的解码出图（naturalWidth>0）—— 否则还是空格子；
  //   2) 走的是 ?thumb=512 缩略图 —— 防止有人改回去。
  // 等待必须显式：实测点击后 ~1.2s 还在骨架屏（列表 676ms + 40 张缩略图并发），
  // 固定 sleep 会随机误报。给 15s 上限（40 张 × 后端首次生缩略图的最坏情况）。
  try {
    await page.waitForFunction(
      () => document.querySelectorAll('img[loading="lazy"]').length > 0,
      { timeout: 15000 })
  } catch (e) { /* 下面统一判 0 */ }
  try {
    await page.waitForFunction(
      () => Array.from(document.querySelectorAll('img[loading="lazy"]'))
        .some((i) => i.naturalWidth > 0),
      { timeout: 15000 })
  } catch (e) { /* naturalWidth 统计为 0 → FAIL */ }
  const grid = await page.evaluate(() => {
    const imgs = Array.from(document.querySelectorAll('img[loading="lazy"]'))
    return {
      total: imgs.length,
      decoded: imgs.filter((i) => i.naturalWidth > 0).length,
      thumbs: imgs.filter((i) => i.currentSrc && i.currentSrc.includes('thumb=512')).length,
    }
  })
  await page.screenshot({ path: SHOT + '/t2i_history_perf.png' })
  console.log(`  网格图片 total=${grid.total} 已解码=${grid.decoded} 走缩略图=${grid.thumbs}`)
  assert(grid.decoded > 0, `历史网格应有图片成功解码（实际 ${grid.decoded}/${grid.total}）—— 仍是空格子`)
  assert(grid.thumbs > 0, `历史网格应走 ?thumb=512 缩略图（实际 ${grid.thumbs}/${grid.decoded}）`)

  // 滚动流畅度测量（2026-09-26 卡顿修复回归）：历史容器视口仅 391px、内容 7276px ≈ 18.6 屏，
  // 40 张大卡若全部参与布局与绘制，滚到底时 30 张同时重绘 → 最长帧实测 372ms（肉眼「一卡一卡」）。
  // 修法：.asset-card 加 content-visibility:auto + contain-intrinsic-size，img 加 decoding="async"；
  // 后端 build_thumbnail 已移入线程池，不再阻塞事件循环。
  // 测「热滚动」：先滚一遍把图全部拉起来，再回滚一遍测帧。
  // 首次滚动会触发成批图片下载+解码，帧时被网络/解码污染（实测 P95 可达 291ms），
  // 那属于「加载」而非「卡顿」。稳定态的操作流畅度才是有意义、可回归的指标。
  const scroll = await page.evaluate(async () => {
    const sc = document.querySelector('.res-content')
    if (!sc) return { err: 'no .res-content' }
    const sweep = async () => {
      const frames = []
      let last = performance.now()
      let running = true
      const tick = () => { const n = performance.now(); frames.push(n - last); last = n; if (running) requestAnimationFrame(tick) }
      requestAnimationFrame(tick)
      // 真实滚轮速度：约 100px / 60ms ≈ 1667px/s（首轮要扫完 7276px ≈ 4.4s，足够长）。
      // 早先用 320px/55ms ≈ 5900px/s，是真实滚轮的 4 倍，会把「渲染跟不上极端速度」误判成卡顿。
      for (let step = 0; step < 72; step++) {
        sc.scrollTop += 100
        await new Promise((r) => setTimeout(r, 60))
      }
      running = false
      await new Promise((r) => setTimeout(r, 80))
      return frames.slice(2)
    }
    sc.scrollTop = 0
    await sweep()                       // 冷：把图拉起来
    await new Promise((r) => setTimeout(r, 600))
    sc.scrollTop = 0
    await new Promise((r) => setTimeout(r, 200))
    const f = (await sweep()).sort((a, b) => a - b)   // 热：这才是操作流畅度
    return {
      frames: f.length,
      median: f.length ? +f[Math.floor(f.length / 2)].toFixed(1) : 0,
      p95: f.length ? +f[Math.floor(f.length * 0.95)].toFixed(1) : 0,
      max: f.length ? +f[f.length - 1].toFixed(1) : 0,
    }
  })
  // 帧率只作参考输出，不作硬断言：实测同一份代码连跑，最长帧在 66~517ms 抖动
  // （受机器负载、后台进程、GC 影响），做断言必然时红时绿。真正能锁回归的是下面
  // 两条确定性断言（CSS 是否真的生效）—— 它们不受负载影响。
  console.log(`  滚动帧时（参考，不断言）：中位 ${scroll.median}ms / P95 ${scroll.p95}ms / 最长 ${scroll.max}ms（${scroll.frames} 帧）`)
  assert(!scroll.err, `.res-content 滚动容器应存在（${scroll.err || ''}）`)

  // 卡顿修复的两条确定性断言：画面外卡片跳过渲染 + 解码不阻塞主线程。
  // 注：样式在独立 CSS 产物里（index-*.css），改样式后必须 rebuild 才生效，
  // 这两条正好也能拦住「只改源码没 rebuild」这类部署遗漏。
  const css = await page.evaluate(() => {
    const card = document.querySelector('.asset-card')
    const img = document.querySelector('img[loading="lazy"]')
    const cs = card && getComputedStyle(card)
    return {
      contentVisibility: cs ? cs.contentVisibility : null,
      intrinsicSize: cs ? cs.containIntrinsicSize : null,
      decoding: img ? img.decoding : null,
    }
  })
  console.log(`  卡片渲染优化：content-visibility=${css.contentVisibility} / contain-intrinsic-size=${css.intrinsicSize} / img decoding=${css.decoding}`)
  assert(css.contentVisibility === 'auto',
    `.asset-card 应带 content-visibility:auto（实际 ${css.contentVisibility}）—— 画面外卡片未跳过渲染，滚动会掉帧`)
  assert(css.decoding === 'async',
    `历史网格 img 应带 decoding="async"（实际 ${css.decoding}）—— 解码会阻塞主线程`)

  assert(errs.length === 0, `页面不应有 JS 错误（${errs.join(' | ')}）`)
  await ctx.close()
} finally {
  await browser.close()
}

console.log('\n==============================')
if (fails.length) { console.log(`RESULT: FAIL (${fails.length})`); process.exit(1) }
console.log('RESULT: ALL PASS')

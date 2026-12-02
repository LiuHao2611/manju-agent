// tests/verify_qq_plan_batch.mjs
// ============================================================================
// 2026-09-11 验收：QQ 机器人「任务中心 → 生图计划（JSON 批量下发）」
//
// 覆盖：
//   1. 真实计划文件 D:/AI/json/生图计划1.json 解析为 20 条、全部含 正面提示词
//   2. 弹窗导入 JSON → 弹窗内条目预览数量/有效数正确（主面板预览已移入弹窗，2026-09-22）
//   3. 开始前必须选择通道（本地 ComfyUI / 在线云端）
//   4. 点「开始执行计划」→ 后端批量入队 → 提示「已下发 N 条」
//   5. 队列中出现计划任务（计划内任务已入队，单消费者依次执行）
//
// 机器判定：assert + 非零退出码。不污染环境：临时计划只 3 条，finally 统一取消。
// 前置：8099 前端已 build；bridge 8080 在跑；main 7788 在跑。
// ============================================================================
import { chromium } from 'playwright'
import fs from 'node:fs'
import path from 'node:path'

const BASE = 'http://127.0.0.1:8099'
const BRIDGE = 'http://127.0.0.1:8080'
const OUT_DIR = 'D:/AI/manju_agent/tests/_artifacts'
fs.mkdirSync(OUT_DIR, { recursive: true })

const REAL_PLAN = 'D:/AI/json/生图计划1.json'
const SMOKE_PLAN = path.join(OUT_DIR, 'plan_smoke.json')

const FAIL = []
function assert(cond, msg) {
  const ok = !!cond
  console.log((ok ? '  PASS ' : '  FAIL ') + msg)
  if (!ok) FAIL.push(msg)
}

// 小量冒烟计划（3 条，含中文键 + 英文别名 + 缺提示词被拒场景由后端覆盖）
const smoke = [
  { '序号': 1, '正面提示词': 'smoke cat, cinematic', '图片名称': 'cat', '宽': 720, '高': 1280 },
  { '序号': 2, 'prompt': 'smoke dog', 'name': 'dog', 'negative': 'blur' },
  { '序号': 3, '正面提示词': 'smoke city', '宽': 1024, '高': 1024 },
]
fs.writeFileSync(SMOKE_PLAN, JSON.stringify(smoke, null, 2), 'utf-8')

const browser = await chromium.launch({ headless: true })
const ctx = await browser.newContext({ viewport: { width: 1440, height: 940 } })
const page = await ctx.newPage()
const pageErrors = []
page.on('pageerror', (e) => pageErrors.push(e.message))
page.on('console', (m) => { if (m.type() === 'error') pageErrors.push('console: ' + m.text()) })

// 防旧 bundle
await page.route('**/*', (route) => {
  const h = { ...route.request().headers(), 'cache-control': 'no-cache', pragma: 'no-cache' }
  route.continue({ headers: h })
})

async function apiGet(p) {
  const r = await page.evaluate(async (url) => {
    const res = await fetch(url, { cache: 'no-store' })
    return res.json()
  }, BRIDGE + p)
  return r
}
async function apiPost(p, body) {
  const r = await page.evaluate(async ({ url, b }) => {
    const res = await fetch(url, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(b) })
    try { return await res.json() } catch { return {} }
  }, { url: BRIDGE + p, b: body })
  return r
}

const createdSeqs = []
try {
  // ---- [0] 真实文件格式校验（不真正下发，只验证解析）----
  const raw = fs.readFileSync(REAL_PLAN, 'utf-8')
  let realItems = []
  try { realItems = JSON.parse(raw) } catch (e) { /* handled below */ }
  assert(Array.isArray(realItems), '生图计划1.json 是 JSON 数组')
  assert(realItems.length === 20, `生图计划1.json 共 ${realItems.length} 条（期望 20）`)
  const allHavePrompt = realItems.every((it) => (it['正面提示词'] || it.prompt || '').toString().trim().length > 0)
  assert(allHavePrompt, '生图计划1.json 每条都含 正面提示词')

  // ---- [1] 进入任务中心 ----
  await page.goto(BASE + '/qq-bridge', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.qq-panel', { timeout: 15000 })
  const taskTab = page.locator('.qq-tabs button', { hasText: '任务中心' })
  assert(await taskTab.count() === 1, '任务中心页签存在')
  await taskTab.click()
  await page.waitForSelector('.qq-tc', { timeout: 10000 })
  await page.waitForSelector('.tc-plan', { timeout: 10000 })
  await page.waitForTimeout(800)

  // ---- [2] 弹窗导入冒烟计划 → 弹窗内条目预览（主面板预览已于 2026-09-22 移入导入弹窗）----
  await page.locator('.tc-plan-file', { hasText: '导入 / 导出计划' }).first().click()
  await page.waitForSelector('.tc-import-box', { timeout: 8000 })
  const fileInput = page.locator('.tc-import-sec .tc-drop-zone input[type=file]')
  await fileInput.setInputFiles(SMOKE_PLAN)
  await page.waitForSelector('.tc-import-items', { timeout: 10000 })
  await page.waitForTimeout(400)
  const previewCount = await page.locator('.tc-import-item').count()
  assert(previewCount === 3, `弹窗预览列出 ${previewCount} 条（期望 3）`)
  const validCount = await page.locator('.tc-import-item:not(.bad)').count()
  assert(validCount === 3, `弹窗预览有效数 ${validCount}（期望 3）`)
  // 关闭弹窗：条目保留在 planItems/planText，供主面板「开始执行计划」继续使用
  await page.locator('.tc-import-head button', { hasText: '✕' }).click()
  await page.waitForSelector('.tc-import-box', { state: 'detached', timeout: 5000 })

  // ---- [3] 选择通道（本地 ComfyUI）----
  const localRadio = page.locator('.tc-radio', { hasText: '本地 ComfyUI' })
  await localRadio.click()
  await page.waitForTimeout(150)
  const channelOn = await page.locator('.tc-radio.on', { hasText: '本地 ComfyUI' }).count()
  assert(channelOn === 1, '已选中「本地 ComfyUI」通道')

  // ---- [4] 执行计划 → 后端批量入队 ----
  const goBtn = page.locator('button', { hasText: '开始执行计划' })
  assert(await goBtn.isEnabled(), '执行按钮可用（计划有效时）')
  await goBtn.click()
  await page.waitForSelector('.tc-plan-msg', { timeout: 15000 })
  const msg = (await page.locator('.tc-plan-msg').innerText()).trim()
  assert(/已下发\s*3\s*条/.test(msg), `提示「已下发 3 条」，实际：「${msg}」`)
  assert(!/缺 正面提示词/.test(msg), '无被拒提示（3 条均有效）')

  // ---- [5] 队列中出现计划任务 ----
  const snap = await apiGet('/api/qq/queue')
  const queued = (snap.queued || []).concat(snap.history || [])
  const hit = queued.filter((j) => (j.prompt || '').includes('smoke '))
  assert(hit.length >= 3, `队列/历史命中 ${hit.length} 条 smoke 计划任务（期望 ≥3）`)
  hit.forEach((j) => createdSeqs.push(j.seq))

  // ---- [6] 无前端运行时错误 ----
  assert(pageErrors.length === 0, `无前端运行时错误（${pageErrors.length} 条）` +
    (pageErrors.length ? '：' + pageErrors.slice(0, 3).join(' | ') : ''))

} catch (e) {
  assert(false, '异常终止：' + (e.message || e))
} finally {
  // 清理：取消本轮下发的计划任务
  for (const seq of createdSeqs) {
    try { await apiPost('/api/qq/queue/cancel', { seq }) } catch { /* ignore */ }
  }
  try { fs.unlinkSync(SMOKE_PLAN) } catch { /* ignore */ }
  await browser.close()
}

if (FAIL.length) {
  console.log('\nQQ_PLAN_BATCH_FAIL: ' + FAIL.length + ' 项未通过')
  process.exit(1)
} else {
  console.log('\nQQ_PLAN_BATCH_OK: 生图计划批量下发全流程通过')
  process.exit(0)
}

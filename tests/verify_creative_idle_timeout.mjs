// 验证：创意工坊·创作工作台「创作超时」看门狗必须基于「空闲时长」而非「总耗时」（2026-09-17）
//
// 背景（真实故障 cs_ecb1b5f597ea4d30）：
//   前端看门狗写的是 `Date.now() - runningSince > 180000`（本轮开始至今超过 3 分钟就报超时），
//   但注释/意图是「3 分钟仍 running 且**无新进展**」。当前模型 glm-5-3-flash 单次流式调用
//   60~120s，整轮创作多步串行必然超过 3 分钟 → 后端仍在正常产出，前端却弹「创作超时 /
//   模型超过 3 分钟未响应，可能已挂起」，把正常长任务误报成挂起。
//
// 修复后语义：只有「连续 idleTimeoutMs 毫秒没有任何新进展（WS 事件 / 轮询发现节点·记录·状态·成品变化）」
//   才判定挂起。阈值默认 180000ms，可用 localStorage['wn_creative_idle_ms'] 覆盖（本测试用 6000ms 加速）。
//
// 断言：
//   ① 源码：看门狗用 lastActivityAt + idleTimeoutMs()，且不再用 runningSince>固定值；
//      onWs 会刷新 lastActivityAt；start/refine 初始化它；session_done/stop 清零它。
//   ② 行为·持续有进展：每轮轮询都返回新的记录 → 即使总耗时远超阈值，也**不得**弹「创作超时」。
//   ③ 行为·进展停止：轮询不再有变化 → 超过阈值后**必须**弹「创作超时」。
// 零模型成本：只 mock 会话列表/详情/start 三条接口。
import { chromium } from 'playwright'
import { readFileSync } from 'fs'

const FRONT = process.env.MANJU_FRONT || 'http://127.0.0.1:8099'
const SRC = 'd:/AI/manju_agent/src/components/creative/Workbench.vue'
const SID = 'cs_mock_idle'
const IDLE_MS = 6000 // 阈值（测试用，远小于默认 3 分钟）
const POLL_MS = 3000 // 前端轮询间隔

function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }
const fx = (data) => JSON.stringify({ code: 0, data, message: '', timestamp: Date.now() })
const src = readFileSync(SRC, 'utf8')

// ---- A. 源码静态断言 ----
assert(/const lastActivityAt = ref\(0\)/.test(src), '应有 lastActivityAt 活动时间戳')
assert(/function idleTimeoutMs\(/.test(src), '应有 idleTimeoutMs() 阈值函数')
assert(/Date\.now\(\) - lastActivityAt\.value > idleTimeoutMs\(\)/.test(src),
  '看门狗应基于「空闲时长 lastActivityAt」判定')
assert(!/Date\.now\(\) - runningSince\.value > 180000/.test(src),
  '看门狗不应再基于「总耗时 runningSince」判定（否则慢模型正常长任务被误报）')
assert(/function onWs[\s\S]{0,400}lastActivityAt\.value = Date\.now\(\)/.test(src),
  'onWs 收到进展事件应刷新 lastActivityAt')
assert(/lastActivityAt\.value = Date\.now\(\)[\s\S]{0,120}refineTimedOut\.value = false/.test(src),
  'start/refine 应初始化 lastActivityAt')
assert(/event === 'session_done'[\s\S]{0,200}lastActivityAt\.value = 0/.test(src),
  'session_done 应清零 lastActivityAt')
assert(/function sessionSig\(/.test(src), '应有 sessionSig() 进展指纹用于轮询兜底')

const browser = await chromium.launch({ headless: true })
const ctx = await browser.newContext({ ignoreHTTPSErrors: true, ignoreHTTPCache: true })
const page = await ctx.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))

// 阈值下发（页面脚本执行前）
await page.addInitScript((ms) => {
  try { localStorage.setItem('wn_creative_idle_ms', String(ms)) } catch (_) {}
}, IDLE_MS)

let started = false
let phase = 'grow'   // grow=持续有新进展 / frozen=进展停止
let poll = 0

function mkSession() {
  poll++
  const recs = [{ record_id: 'rc_user', session_id: SID, seq: 1, round_no: 1, type: '用户',
    summary: '测试主题', full_text: '测试主题' }]
  if (started) {
    // grow：记录数随轮询递增（有新进展）；frozen：恒定（无进展）
    const n = phase === 'grow' ? poll : 1
    for (let i = 0; i < n; i++) {
      recs.push({ record_id: `rc_g${i}`, session_id: SID, seq: 10 + i, round_no: 1, type: '思考',
        summary: '进展 ' + i, full_text: '进展 ' + i, duration_ms: 1200 })
    }
  }
  return {
    session_id: SID, title: '空闲超时验证', mode: '主题',
    status: started ? '进行中' : '已完成', round_no: 1, role_id: 'cr_builtin_painter',
    input: { text: '测试主题' }, nodes: [], outputs: [], records: recs,
    updated_at: started ? (phase === 'grow' ? 't' + poll : 'tfrozen') : 't0',
  }
}

async function hasTimeoutDialog() {
  return (await page.locator('.cd-box', { hasText: '创作超时' }).count()) > 0
}

try {
  await page.route('**/api/v1/creative/**', async (route) => {
    const u = route.request().url()
    const method = route.request().method()
    if (/\/creative\/session\/list/.test(u)) {
      return route.fulfill({ status: 200, contentType: 'application/json',
        body: fx({ items: [{ session_id: SID, title: '空闲超时验证', mode: '主题',
          status: started ? '进行中' : '已完成', role_id: 'cr_builtin_painter', updated_at: 't0' }] }) })
    }
    if (new RegExp('/creative/session/' + SID + '/start').test(u)) {
      started = true
      return route.fulfill({ status: 200, contentType: 'application/json', body: fx({}) })
    }
    if (new RegExp('/creative/session/' + SID + '/stop').test(u)) {
      return route.fulfill({ status: 200, contentType: 'application/json', body: fx({}) })
    }
    if (new RegExp('/creative/session/' + SID + '/context').test(u)) {
      return route.fulfill({ status: 200, contentType: 'application/json', body: fx({ used: 0, limit: 0 }) })
    }
    if (method === 'GET' && new RegExp('/creative/session/' + SID + '(\\?|$)').test(u)) {
      return route.fulfill({ status: 200, contentType: 'application/json', body: fx({ session: mkSession() }) })
    }
    return route.fallback()
  })

  await page.goto(FRONT + '/creative', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.chat-area', { timeout: 15000 })

  // 开启一次创作（status 初始 已完成 → 输入框可用；点开始后进入 running 并启动轮询）
  await page.locator('.chat-area').first().fill('空闲超时验证主题')
  const goBtn = page.locator('.chat-send', { hasText: '开始创作' }).first()
  await goBtn.click()

  // ---- B. 持续有进展：总耗时远超阈值也不得报超时 ----
  // 阈值 6s、轮询 3s；等待 ~13s（≈4 个轮询周期）期间每轮都有新记录 → 不得弹超时
  await page.waitForTimeout(13000)
  assert(!(await hasTimeoutDialog()),
    `持续有新进展时不得弹「创作超时」（已等待 13s > 阈值 ${IDLE_MS}ms，但每轮轮询都有新记录）`)
  assert(await page.locator('.chat-area').first().isDisabled(),
    '持续进行中时输入框应保持禁用（running 未被误置为 false）')

  // ---- C. 进展停止：超过阈值必须报超时 ----
  phase = 'frozen'
  let fired = false
  for (let i = 0; i < 16; i++) { // 最多等 ~16s
    if (await hasTimeoutDialog()) { fired = true; break }
    await page.waitForTimeout(1000)
  }
  assert(fired, `进展停止后应弹「创作超时」（阈值 ${IDLE_MS}ms，已等待约 ${IDLE_MS + 10000}ms）`)
  const msg = await page.locator('.cd-box', { hasText: '创作超时' }).first().innerText()
  assert(/3 分钟没有任何新进展/.test(msg) || /没有任何新进展/.test(msg),
    '超时文案应说明「没有任何新进展」而非笼统「未响应」。实际：' + msg.replace(/\s+/g, ' ').slice(0, 120))

  assert(errors.length === 0, '页面不应有 JS 错误: ' + errors.join(' | '))
  console.log(`IDLE_TIMEOUT_OK idle_ms=${IDLE_MS} polls=${poll}`)
  await browser.close()
} catch (e) {
  console.error('IDLE_TIMEOUT_FAIL:', e.message)
  if (errors.length) console.error('pageerrors:', errors.join(' | '))
  try { await browser.close() } catch (_) {}
  process.exit(1)
}

// 【回归用例·2026-09-28】创作工作台「点了开始要等十几秒才看到『思考中…』」
//
// 背景：后端 /start 先跑一段非流式 chat 做意图解析（实测 12.6s），该阶段不写任何
// creative_records；中栏「思考中…」此前只由真实记录驱动，于是这段空窗期界面毫无反馈。
// 修复后改为「前端乐观 live 标记」，本用例钉死：点确认创作后必须在预算时间内看到「思考中…」。
//
// 用法：node tests/verify_workbench_thinking_latency.mjs
//   环境变量：WN_BASE（默认 http://127.0.0.1:8099）、WN_THEME（创作主题）、
//             WN_THINK_BUDGET_MS（预算毫秒，默认 4000）
// 退出码：0 = 全部通过；1 = 有用例失败（机器判定，不靠肉眼读日志）
import { chromium } from 'playwright'

const BASE = (process.env.WN_BASE || 'http://127.0.0.1:8099').replace(/\/+$/, '')
const THEME = process.env.WN_THEME || '小蛇化形的少女在现代都市的成长故事'
const BUDGET_MS = Number(process.env.WN_THINK_BUDGET_MS || 4000)
const POLL_MS = 100

const log = (...a) => console.log('[verify]', ...a)
let failed = 0
function check(ok, name, detail) {
  console.log(`${ok ? 'PASS' : 'FAIL'} · ${name}${detail ? ' :: ' + detail : ''}`)
  if (!ok) failed++
}

const browser = await chromium.launch({ headless: true })
try {
  const page = await browser.newPage({ viewport: { width: 1680, height: 1000 } })
  const pageErrors = []
  const apiFailures = []
  let startCalled = false
  page.on('pageerror', (e) => pageErrors.push(String(e)))
  page.on('console', (m) => { if (m.type() === 'error') pageErrors.push('console: ' + m.text()) })
  page.on('requestfailed', (r) => {
    const u = r.url()
    if (u.includes('/api/')) apiFailures.push((u.split('/api/')[1] || u) + ' :: ' + ((r.failure() || {}).errorText || ''))
  })
  // 用 request 而非 response：/start 的响应要等意图解析跑完（约 12s）才回来，
  // 用 response 会在断言时还没触发，导致「明明发了请求却判失败」。
  page.on('request', (r) => {
    // 实际路径：`/api/v1/creative/session/{sid}/start`（见 src/api.js creativeSessionStart）
    if (r.method() === 'POST' && /\/creative\/session\/[^/]+\/start/.test(r.url())) startCalled = true
  })

  log('打开', BASE + '/creative')
  const resp = await page.goto(BASE + '/creative', { waitUntil: 'domcontentloaded' })
  check(!!resp && resp.ok(), '页面可访问', resp ? 'HTTP ' + resp.status() : 'no response')

  // 必须等首屏异步请求（会话列表 / session 拉取）落地：loadSession() 会用后端 input.text
  // 覆盖本地 text，若抢在它之前填主题，输入会被静默吞掉（取证结论，见回报）。
  await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => {})
  const area = page.locator('textarea.chat-area').first()
  await area.waitFor({ state: 'visible', timeout: 30000 })
  const thinkList = page.locator('.think-list')
  await thinkList.waitFor({ state: 'visible', timeout: 15000 })

  // 基线：发送前中栏不应已有「思考中…」（否则说明上一次运行残留）
  const before = await thinkList.locator('text=思考中…').count()
  check(before === 0, '发送前中栏无「思考中…」残留', 'count=' + before)

  await area.fill(THEME)

  // ---- 真实用户路径：▶ 开始创作 → 创作确认弹窗 → 确认创作 ----
  // 后台 loadSession() 会用后端 input.text 覆盖本地主题，可能把刚填的内容抹掉（按钮随之变灰）。
  // 这里显式「填 → 等按钮亮起」重试几轮，避免把环境竞态误判成功能失败。
  const sendBtn = page.locator('button.chat-send').first()
  let enabledSend = false
  for (let i = 0; i < 40 && !enabledSend; i++) {
    if (await sendBtn.isDisabled().catch(() => true)) {
      await area.fill(THEME).catch(() => {})
      await page.waitForTimeout(250)
      continue
    }
    enabledSend = true
  }
  check(enabledSend, '「开始创作」按钮可用（主题未被后台覆盖）', 'enabled=' + enabledSend)
  await sendBtn.click()
  // 创作确认弹窗是 Workbench.vue 内联面板：遮罩 .cf-mask / 确认按钮 .cf-foot .wb-btn.primary
  const mask = page.locator('.cf-mask')
  await mask.waitFor({ state: 'visible', timeout: 5000 }).catch(() => {})
  const confirmBtn = page.locator('.cf-mask .cf-foot button.primary').first()
  const confirmLabel = (await confirmBtn.innerText().catch(() => '')) || ''
  check((await mask.isVisible().catch(() => false)) && confirmLabel.includes('确认'),
    '创作确认弹窗已弹出', 'button="' + confirmLabel.trim() + '"')
  // 主题不能被后台 loadSession 吞掉，否则「确认创作」会因 canStart=false 而点不动
  const cfBody = (await page.locator('.cf-mask .cf-body').innerText().catch(() => '')) || ''
  check(cfBody.includes(THEME.slice(0, 6)), '确认弹窗内主题未被后台覆盖吞掉',
    cfBody.replace(/\s+/g, ' ').slice(-40))

  // 「确认创作」:disabled="!canStart"：主题被吞时会一直是灰的，这里显式自证可点再计时
  let enabled = false
  for (let i = 0; i < 50 && !enabled; i++) {
    enabled = await confirmBtn.isEnabled().catch(() => false)
    if (!enabled) await page.waitForTimeout(100)
  }
  check(enabled, '「确认创作」按钮可点击（canStart 为真）', 'enabled=' + enabled)

  // 计时起点 = 用户点「确认创作」的那一刻
  const t0 = Date.now()
  await confirmBtn.click()

  let appearMs = -1
  let dotAtAppear = false
  let firstRecordMs = -1
  const deadline = t0 + BUDGET_MS + 20000
  while (Date.now() < deadline) {
    if (appearMs < 0 && (await thinkList.locator('text=思考中…').count()) > 0) {
      appearMs = Date.now() - t0
      // 呼吸点必须在「思考中」出现的那一刻判定（等待期结束后再查会失真）
      dotAtAppear = (await thinkList.locator('.wb-empty-dot').count()) > 0
        || (await thinkList.locator('.steps-live-dot').count()) > 0
    }
    // 后端第一条真实记录（取证用，不参与断言）
    if (firstRecordMs < 0 && (await page.locator('.think-list .think, .think-list .ai-msg').count()) > 0) {
      firstRecordMs = Date.now() - t0
    }
    if (appearMs >= 0 && firstRecordMs >= 0) break
    await page.waitForTimeout(POLL_MS)
  }
  log('思考中出现耗时 =', appearMs, 'ms；后端首条真实记录耗时 =', firstRecordMs, 'ms')

  check(
    appearMs >= 0 && appearMs <= BUDGET_MS,
    `点确认创作后 ${BUDGET_MS / 1000}s 内中栏出现「思考中…」`,
    `实测 ${appearMs}ms / 预算 ${BUDGET_MS}ms（修复前约 12.6s+）`,
  )

  // 反馈必须是「正在跑」的可见态（呼吸点），不能只是静态文字
  check(dotAtAppear, '等待态带呼吸点指示（非静默等待）', 'dot=' + dotAtAppear)

  // 诚实性：界面显示「思考中…」必须对应**真的在跑**，即 /session/start 确实被调用
  check(startCalled, '「思考中…」对应真实创作请求（已发出 /session/start）', 'startCalled=' + startCalled)

  // CLOSE-02：运行期不得有前端未捕获异常 / API 请求失败
  check(apiFailures.length === 0, '运行期无 API 请求失败', apiFailures.slice(0, 3).join(' | ') || '无')
  const realErrors = pageErrors.filter((t) => !/Failed to load resource/.test(t))
  check(realErrors.length === 0, '运行期无前端未捕获异常', realErrors.slice(0, 3).join(' | ') || '无')
} catch (e) {
  failed++
  console.log('FAIL · 用例执行异常 ::', e && e.stack ? e.stack.split('\n').slice(0, 4).join(' | ') : e)
} finally {
  await browser.close()
}

console.log(failed === 0 ? '\n=== 全部通过 ===' : `\n=== 失败 ${failed} 项 ===`)
process.exit(failed === 0 ? 0 : 1)

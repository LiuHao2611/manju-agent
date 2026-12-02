// 【回归用例·2026-09-28】创作工作台「全量对齐官方自由画布 aichat 前端展示」
//
// 官方真值全部取自只读取证（official_canvas/ 对 AI 只读，未做任何修改）：
//   · assets/index-DXkZcNBX.js        —— ThinkingBlock / ThinkingStepItem / prepareThinkingSteps
//                                         / quick_actions 渲染与派发 / assistant_response_disclaimer
//   · assets/index-BkYdSifV.css       —— quickActionBtn / thinking-block 样式真值
//   · local_server.py:4638-4666       —— 「文档已保存在 **/剧本/第一集** 目录下…」与 quick_actions 四选
//
// 本用例钉死四块对齐点：
//   ① 步骤条（150 字截断 / 状态图标 ✓⏳❌ / running·failed 左边框 / header 文案）
//   ② 建议向 quick_actions（挂在每条 AI 消息下方 + pill 形 + style primary/danger）
//   ③ 文件落地位置说明（真实落盘路径）
//   ④ AI 偏差提示（官方 assistant_response_disclaimer 逐字文案）
//
// 两段式：
//   Phase A（静态）：直接读源码 + 构建产物做断言，无需浏览器，秒级反馈。
//   Phase B（E2E） ：真实跑一次创作，断言 DOM。服务不可达时自动跳过并退出码 0（不算失败），
//                    因为 Phase A 已经能把"文案/类名/阈值/样式"是否落地钉死。
//
// 退出码：0 = 通过（含"跳过"）；1 = 有用例失败（机器判定，不靠肉眼读日志）
import { chromium } from 'playwright'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const ROOT = path.resolve(__dirname, '..')

const BASE = (process.env.WN_BASE || 'http://127.0.0.1:8099').replace(/\/+$/, '')
const THEME = process.env.WN_THEME || '小蛇化形的少女在现代都市的成长故事'
const RUN_E2E = process.env.WN_SKIP_E2E !== '1'
// 一整轮创作（意图解析 + LLM 生成 + 落盘）预算；超时不再等，交给断言判定
const RUN_BUDGET_MS = Number(process.env.WN_RUN_BUDGET_MS || 240000)

let failed = 0
let passed = 0
let skipped = 0
function check(ok, name, detail) {
  if (ok) passed++
  else failed++
  console.log(`${ok ? 'PASS' : 'FAIL'} · ${name}${detail ? ' :: ' + detail : ''}`)
}
function skip(name, why) {
  skipped++
  console.log(`SKIP · ${name} :: ${why}`)
}
const log = (...a) => console.log('[parity]', ...a)

// ---------------------------------------------------------------------------
// Phase A：静态对齐断言（读源码 + 构建产物）
// ---------------------------------------------------------------------------
function phaseA() {
  console.log('\n===== Phase A · 静态对齐断言 =====')
  const src = fs.readFileSync(path.join(ROOT, 'src/components/creative/Workbench.vue'), 'utf8')

  // ---- ① 步骤条 ----
  check(/STEP_COLLAPSE_THRESHOLD\s*=\s*150/.test(src),
    '① 步骤正文截断阈值 = 150（官方 COLLAPSE_THRESHOLD=150）')
  check(/slice\(0,\s*STEP_COLLAPSE_THRESHOLD\)[\s\S]{0,12}…/.test(src),
    '① 超长步骤折叠态只显前 150 字 + 省略号')
  check(/function stepStatusIcon[\s\S]{0,260}⏳[\s\S]{0,160}❌/.test(src),
    '① 步骤状态图标 ✓/⏳/❌（官方 ThinkingStepItem 同款）')
  check(/\.step-item\.run\s*\{\s*border-left:\s*2px solid var\(--s-warning/.test(src),
    '① running 步骤左边框 2px warning（官方 border-l-2 border-warning）')
  check(/\.step-item\.fail\s*\{\s*border-left:\s*2px solid var\(--s-danger/.test(src),
    '① failed 步骤左边框 2px danger（官方 border-l-2 border-error）')
  check(/已完成 \(/.test(src) && /思考中…/.test(src),
    '① 步骤条 header 文案沿用「已完成 (N步)」/「思考中…」')

  // ---- ② 建议向 quick_actions ----
  // 官方形态：按钮挂在**每条 assistant 消息**下方（不是输入栏上方）
  check(/class="qa-row"/.test(src), '② 建议向渲染在 AI 消息下方（官方 .qa-* 消息内形态）')
  check(/\.qa-btn\s*\{[\s\S]{0,320}border-radius:\s*20px/.test(src),
    '② 建议向按钮 pill 圆角 20px（官方 4px 12px / radius 20px / 12px）')
  check(/\.qa-btn\.primary\s*\{[\s\S]{0,200}font-weight:\s*600/.test(src),
    '② 建议向 style=primary 加粗描边（官方 primary 变体）')
  check(/\.qa-btn\.danger\s*\{[\s\S]{0,200}--s-danger/.test(src),
    '② 建议向 style=danger 描边告警色（官方 danger 变体）')
  check(/action_type|send_message/.test(src), '② 建议向保留官方 action_type 派发语义')
  check(/function runQuickAction[\s\S]{0,500}payload\.text[\s\S]{0,120}qa\.label/.test(src),
    '② 派发回退到 label（官方 `case "send_message": Ge = Se.payload?.text || Se.label`）')

  // ---- ③ 文件落地位置说明 ----
  check(/文档已保存在/.test(src), '③ 落地说明文案「文档已保存在」已落地')
  check(/可在下方成品卡查看和编辑/.test(src), '③ 落地说明含「可在…查看和编辑」（官方同句）')
  check(/function roundLandedInfo[\s\S]{0,600}file_path/.test(src),
    '③ 落地路径取自本轮「输出」记录 tool_data.file_path（真实落盘，非编造）')
  check(/if \(!p\) return null/.test(src), '③ 取不到 file_path 就不渲染（不编造路径）')

  // ---- ④ AI 偏差提示（官方 assistant_response_disclaimer$1 逐字） ----
  const OFFICIAL_DISCLAIMER = 'AI 回复可能存在偏差，请自行核对；若结果不符合预期，您可以尝试编辑历史对话，从对应位置重新开始对话。'
  check(src.includes(OFFICIAL_DISCLAIMER),
    '④ 偏差提示逐字对齐官方 assistant_response_disclaimer$1')

  // ---- 构建产物里也必须带（防止"源码改了没构建/构建覆盖了"） ----
  const distDir = path.join(ROOT, 'frontend/dist/assets')
  if (!fs.existsSync(distDir)) {
    check(false, '④ 构建产物目录存在', distDir)
  } else {
    const files = fs.readdirSync(distDir)
      .filter((f) => f.startsWith('index-') && f.endsWith('.js'))
    let hitDisclaimer = false
    let hitLanded = false
    let hitQaBtn = false
    for (const f of files) {
      const t = fs.readFileSync(path.join(distDir, f), 'utf8')
      if (t.includes(OFFICIAL_DISCLAIMER)) hitDisclaimer = true
      if (t.includes('文档已保存在')) hitLanded = true
      if (t.includes('qa-btn') || t.includes('qa_row')) hitQaBtn = true
    }
    check(hitDisclaimer, '④ 构建产物含偏差提示文案', files.join(','))
    check(hitLanded, '③ 构建产物含落地说明文案', files.join(','))
    check(hitQaBtn, '② 构建产物含建议向按钮样式', files.join(','))
  }
}

// ---------------------------------------------------------------------------
// Phase B：E2E（真实创作，断言 DOM）
// ---------------------------------------------------------------------------
async function reachable() {
  try {
    const c = new AbortController()
    const t = setTimeout(() => c.abort(), 4000)
    const r = await fetch(BASE + '/', { signal: c.signal })
    clearTimeout(t)
    return r.ok
  } catch {
    return false
  }
}

async function phaseB() {
  console.log('\n===== Phase B · 浏览器 E2E =====')
  if (!RUN_E2E) { skip('E2E DOM 断言', 'WN_SKIP_E2E=1'); return }
  if (!(await reachable())) { skip('E2E DOM 断言', '服务不可达 ' + BASE); return }

  const browser = await chromium.launch({ headless: true })
  try {
    const page = await browser.newPage({ viewport: { width: 1680, height: 1000 } })
    await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })

    // 必须等首屏异步请求落地：loadSession() 会用后端 input.text 覆盖本地主题，
    // 抢在它之前填内容会被静默吞掉（取证结论，与 thinking-latency 用例一致）。
    await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => {})
    const thinkList = page.locator('.think-list')
    await thinkList.waitFor({ state: 'visible', timeout: 15000 })

    // ---- 先「＋ 新创作」起一个干净会话 ----
    // 【2026-09-28 取证】E2E 第二跑卡在「确认创作」一直 disabled：`canStart = !!text.value.trim() || 自由`。
    // 上一跑残留的会话有 output → 输入框此时是**追问框**(v-model=refineText)，把主题填进去并不会写
    // `text`，而后端 loadSession 又会把 `text` 恢复成空 → canStart 恒 false。必须先新起会话，
    // 否则断言的是"上一次运行的残留状态"，而不是本次改动。
    const newBtn = page.locator('button', { hasText: '新创作' }).first()
    await newBtn.waitFor({ state: 'visible', timeout: 15000 }).catch(() => {})
    if (await newBtn.isVisible().catch(() => false)) {
      await newBtn.click()
      await page.waitForTimeout(800)
      await page.waitForLoadState('networkidle', { timeout: 20000 }).catch(() => {})
    }

    // ---- 真实用户路径：填主题 → ▶开始创作 → 创作确认面板 → 确认创作 ----
    const area = page.locator('textarea.chat-area').first()
    await area.waitFor({ state: 'visible', timeout: 30000 })
    await area.fill(THEME)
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
    check(enabledSend, '创作主题未被后台 loadSession 吞掉（发送按钮可用）', 'enabled=' + enabledSend)
    await sendBtn.click()
    const mask = page.locator('.cf-mask')
    await mask.waitFor({ state: 'visible', timeout: 5000 }).catch(() => {})
    const confirmBtn = page.locator('.cf-mask .cf-foot button.primary').first()
    let enabled = false
    for (let i = 0; i < 50 && !enabled; i++) {
      enabled = await confirmBtn.isEnabled().catch(() => false)
      if (!enabled) await page.waitForTimeout(100)
    }
    check(enabled, '「确认创作」可点击（canStart 为真）', 'enabled=' + enabled)

    // ---- 环境预检：后端库可写 ----
    // 【2026-09-28 取证】E2E 首跑 6 项全 FAIL，根因是后端 `attempt to write a readonly database`
    // （POST /session/{sid}/start -> 500），与本次改动无关。没有这道预检，环境问题会被误判成
    // 功能回归 —— 那是比 bug 更糟的噪声，必须显式区分开。
    let dbWritable = true
    let dbErr = ''
    try {
      const c = new AbortController()
      const to = setTimeout(() => c.abort(), 15000)
      const r = await fetch(BASE + '/api/v1/creative/session/list?limit=1', { signal: c.signal })
      clearTimeout(to)
      const j = await r.json().catch(() => ({}))
      const err = String((j && (j.detail || j.message)) || '')
      if (r.status >= 500 || /readonly|unable to open database/i.test(err)) {
        dbWritable = false
        dbErr = 'HTTP ' + r.status + ' ' + err
      }
    } catch (e) {
      dbWritable = false
      dbErr = String(e && e.message || e)
    }
    if (!dbWritable) {
      skip('E2E DOM 断言', '后端数据库不可写，无法跑真实创作 · ' + dbErr
        + '（请重启后端 7788 后再复跑；Phase A 已覆盖文案/类名/阈值/样式是否落地）')
      console.log('\n----- 结果：PASS ' + passed + ' / FAIL ' + failed + ' / SKIP ' + skipped + ' -----')
      await browser.close().catch(() => {})
      process.exit(failed ? 1 : 0)
    }

    await confirmBtn.click()

    // ---- 等这一轮创作真正跑完（LLM + 落盘），再断言四块对齐点 ----
    const deadline = Date.now() + RUN_BUDGET_MS
    let ready = false
    while (Date.now() < deadline) {
      // 「输出」记录落库后本轮才会有 .wb-landed / .qa-btn
      if ((await page.locator('.wb-landed').count()) > 0) { ready = true; break }
      if ((await page.locator('button.chat-send:not([disabled])').count()) > 0) {
        // 创作已结束但没有落地说明 —— 记录一下，交给下面的断言判定
        ready = true
        break
      }
      await page.waitForTimeout(500)
    }
    log('本轮创作完成等待 =', ready, '(预算', RUN_BUDGET_MS, 'ms)')

    // ② 建议向：挂在每条 AI 消息下方（不是底部输入栏）
    const qaCount = await page.locator('.qa-btn').count()
    check(qaCount > 0, '② AI 消息下方出现建议向按钮', 'count=' + qaCount)
    const qaInMsg = await page.locator('.ai-msg .qa-btn').count()
    check(qaInMsg === qaCount, '② 建议向按钮全部位于 AI 消息内（官方形态）', qaInMsg + '/' + qaCount)
    const qaRadius = await page.locator('.qa-btn').first()
      .evaluate((el) => getComputedStyle(el).borderRadius).catch(() => '')
    check(String(qaRadius).startsWith('20px'), '② 按钮为官方 pill 圆角 20px', 'radius=' + qaRadius)

    // ③ 落地位置说明：文案含真实 .md 落盘路径
    const landed = page.locator('.wb-landed').first()
    if (await landed.count()) {
      const txt = (await landed.innerText()).replace(/\s+/g, ' ').trim()
      check(/文档已保存在 \S+\.md 目录下/.test(txt), '③ 落地说明含真实 .md 路径', txt.slice(0, 140))
    } else {
      check(false, '③ 落地说明渲染', '本轮无 .wb-landed（tool_data.file_path 为空）')
    }

    // ④ 偏差提示
    const dTxt = (await page.locator('.wb-disclaimer').first().innerText().catch(() => ''))
      .replace(/\s+/g, ' ').trim()
    check(dTxt.startsWith('AI 回复可能存在偏差'), '④ 偏差提示渲染在 AI 消息下', dTxt.slice(0, 60))

    // ① 步骤条：header 文案 / 状态图标
    const bars = await page.locator('.steps-bar').count()
    check(bars > 0, '① 步骤条已渲染', 'count=' + bars)
    const barTxt = (await page.locator('.steps-bar').first().innerText().catch(() => ''))
      .replace(/\s+/g, ' ').trim()
    check(/已完成 \(\d+步\)/.test(barTxt) || barTxt.includes('思考中'),
      '① 步骤条 header 为官方「已完成 (N步) / 思考中…」', barTxt)
    const ico = String(await page.locator('.step-ico').first().textContent().catch(() => '')).trim()
    check(['✓', '⏳', '❌'].includes(ico), '① 步骤状态图标为官方同款 ✓/⏳/❌', 'ico=' + ico)
  } finally {
    await browser.close().catch(() => {})
  }
}

phaseA()
await phaseB()
console.log(`\n----- 结果：PASS ${passed} / FAIL ${failed} / SKIP ${skipped} -----`)
process.exit(failed ? 1 : 0)

// 创意工坊·多轮迭代润色（方案 B）端到端验证（2026-09-09）
//
// 两种运行方式：
//  1) 真实全流程（默认，需要在线模型额度可用）：
//       node tests/verify_creative_refine.mjs
//     打开一个「已完成」会话 → 画面卡下方「追问润色」输入 → 追问
//     → 画布出现「— 第 2 轮 —」→ 成品区轮次切换 → 可切回看第 1 轮。
//  2) 夹具模式（在线模型被限流时用，SEED=1）：
//       SEED=1 node tests/verify_creative_refine.mjs
//     用 tests/fixture_creative_two_rounds.py 以真实后端 Agent 代码（仅 mock LLM）
//     造一个两轮会话，再验证前端轮次渲染；结束自动删除该夹具会话。
//
// 断言失败 → 退出码非 0；全部通过 → 打印 CREATIVE_REFINE_UI_OK。
import { chromium } from 'playwright'
import { execFileSync } from 'child_process'
import fs from 'fs'
import path from 'path'

const BASE = 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:7788/api/v1'
const EVIDENCE = path.join('docs', 'evidence')
const FOLLOW_UP = '把头发改成红色，并加一点逆光'
const LONG = 180000
const SEED = !!process.env.SEED

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPCache: true, ignoreHTTPSErrors: true })
const page = await ctx.newPage()
const fail = (msg) => { console.log('FAIL:', msg); process.exitCode = 1 }
const step = (msg) => console.log('· ' + msg)
let seededSid = null

try {
  if (!fs.existsSync(EVIDENCE)) fs.mkdirSync(EVIDENCE, { recursive: true })

  if (SEED) {
    const py = path.join('server', '.venv', 'Scripts', 'python.exe')
    // 必须显式指定 DB：db.py 默认 data/manju_app.db，而运行中的 7788 用 server/_work_snapshot.db
    const dbPath = process.env.MANJU_DB_PATH || path.resolve('server', '_work_snapshot.db')
    const out = execFileSync(py, [path.join('tests', 'fixture_creative_two_rounds.py')], {
      encoding: 'utf8',
      env: { ...process.env, MANJU_DB_PATH: dbPath, PYTHONIOENCODING: 'utf-8' },
    })
    const info = JSON.parse(String(out).trim())
    seededSid = info.session_id
    step('seeded two-round session: ' + JSON.stringify(info))
    if (info.round_no !== 2) fail('夹具会话轮次应为 2，实际 ' + info.round_no)
  }

  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  await page.screenshot({ path: path.join(EVIDENCE, 'creative_refine_01_before.png') })
  step('opened /creative')

  if (SEED) {
    // 夹具会话是最新创建的，进入页面即为当前会话
    await page.locator('.wb-output').waitFor({ state: 'visible', timeout: 30000 })
  } else {
    // 1) 选一个「已完成」的会话（没有就现跑一次首轮创作）
    await page.locator('.wb-top .wb-btn', { hasText: '会话库' }).first().click()
    await page.locator('.wb-lib').waitFor({ state: 'visible', timeout: 10000 })
    const done = page.locator('.lib-item').filter({
      has: page.locator('.li-status', { hasText: '已完成' }),
    }).first()
    if (await done.count()) {
      await done.click()
      step('opened an existing 已完成 session')
    } else {
      step('no 已完成 session, creating one with a real run')
      await page.locator('.wb-lib-mask').click({ position: { x: 20, y: 20 } })
      await page.locator('.wb-btn.primary', { hasText: '新创作' }).first().click()
      await page.locator('.chat-area').first().fill('雨夜街头穿旗袍的女子回眸')
      await page.locator('.chat-send', { hasText: '开始创作' }).first().click()
      await page.locator('.wb-output').waitFor({ state: 'visible', timeout: LONG })
    }
  }
  await page.locator('.wb-output').waitFor({ state: 'visible', timeout: LONG })
  await page.screenshot({ path: path.join(EVIDENCE, 'creative_refine_02_session.png') })

  // 2) 追问入口必须可见（状态=已完成/中断且已有画面卡；新 UI 为 .rf-head「💬 追问润色」v-if="output"）
  if (!(await page.locator('.rf-head').isVisible().catch(() => false))) {
    fail('画面卡下方未出现「追问润色」入口（.rf-head）')
    throw new Error('refine entry missing')
  }
  step('session status: ' + (await page.locator('.wb-status').first().innerText()).trim())

  if (!SEED) {
    // 3) 输入追问并提交（真实调用在线模型；复用底部同一套 chat-area/chat-send，有产出态）
    await page.locator('.wb-chat .chat-area').fill(FOLLOW_UP)
    await page.locator('.wb-chat .chat-send').click()
    step('submitted follow-up: ' + FOLLOW_UP)
    await page.locator('.wb-round-div', { hasText: '第 2 轮' })
      .first().waitFor({ state: 'visible', timeout: LONG })
    step('round-2 divider appeared on canvas')
  }

  // 4) 画布轮次分隔（第 1 轮 / 第 2 轮）
  const divs = await page.locator('.wb-round-div').allInnerTexts()
  if (!divs.some((t) => /第\s*1\s*轮/.test(t))) fail('画布缺少「第 1 轮」分隔，实际：' + divs.join('|'))
  if (!divs.some((t) => /第\s*2\s*轮/.test(t))) fail('画布缺少「第 2 轮」分隔，实际：' + divs.join('|'))
  step('canvas round dividers: ' + divs.join(' | '))

  // 5) 成品区默认停在【最新一轮】+ 轮次切换按钮数 = 当前轮数
  // （不写死第 2 轮：非 SEED 路径会复用会话库里已有的多轮会话，轮数不固定）
  const roundBtns = await page.locator('.out-rounds .wb-btn').count()
  const outRound = await page.locator('.out-round').first().innerText()
  if (!new RegExp('第\\s*' + roundBtns + '\\s*轮').test(outRound))
    fail('成品区未停在最新一轮（应为第 ' + roundBtns + ' 轮），实际：' + outRound)
  if (roundBtns < 2) fail('轮次切换按钮数应 ≥2，实际 ' + roundBtns)
  step('round switch buttons: ' + roundBtns + ' | out-round: ' + outRound)

  // 6) 思考流轮次徽标（验证 WS 实时推送带 round_no）
  const thRound = await page.locator('.think .th-round').count()
  if (thRound < 1) fail('思考流未出现轮次徽标（.th-round）')
  step('think-flow round badges: ' + thRound)

  await page.screenshot({ path: path.join(EVIDENCE, 'creative_refine_03_round2.png') })

  // 7) 切回第 1 轮：画面卡应显示第 1 轮，且提示词与第 2 轮不同（历史轮次不丢）
  // 轮次切换按钮 + 提示词都在可折叠的「剧本卡」输出区内（v-show="!isOutputCollapsed"），先展开
  if (!(await page.locator('.out-body').first().isVisible().catch(() => false))) {
    await page.locator('.out-toggle').first().click()
    await page.waitForTimeout(300)
  }
  const en2 = await page.locator('.out-en').first().innerText()
  // 新 UI 轮次按钮文案 = 「第 N 轮」（Workbench L286），第一个按钮即第 1 轮
  // 用 DOM.click() 触发 @click="switchRound"（避免顶部 sticky .tabs 拦截 pointer 事件）
  await page.locator('.out-rounds .wb-btn', { hasText: '第 1 轮' }).first()
    .evaluate((el) => el.click())
  const outRound1 = await page.locator('.out-round').first().innerText()
  if (!/第\s*1\s*轮/.test(outRound1)) fail('未切回第 1 轮，实际：' + outRound1)
  const en1 = await page.locator('.out-en').first().innerText()
  if (en1 && en1 === en2) fail('第 1 轮与第 2 轮提示词相同（追问未产出新版本）')
  await page.screenshot({ path: path.join(EVIDENCE, 'creative_refine_04_back_to_round1.png') })
  step('switched back to round 1, prompt differs: ' + (en1 !== en2))
} catch (e) {
  fail('exception: ' + (e && e.message ? e.message : e))
} finally {
  if (seededSid) {
    const r = await page.request.delete(API + '/creative/session/' + seededSid)
    step('cleanup seeded session: HTTP ' + r.status())
  }
}

await browser.close()
if (process.exitCode) {
  console.log('CREATIVE_REFINE_UI_FAIL')
} else {
  console.log('CREATIVE_REFINE_UI_OK')
}

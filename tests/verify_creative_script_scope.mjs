// 创意工坊·角色 scope 分流（剧本角色 → 剧本卡）端到端验证（2026-09-10）
//
// 背景：用户反馈「输入主题点了开始半天没反应」。排查结论：后端其实已跑完
// （creative_sessions 状态=已完成、提示词产出节点 title=剧本结构、输出记录已落库），
// 但前端画布为空 —— WS 推送/前端未刷新导致"看不见结果"。
//
// 本测试覆盖两件事：
//  1) 剧本 scope 的会话必须渲染「剧本卡」（梗概 + 起承转合 + 分场），
//     且**不能**再渲染图像提示词卡（.out-en）；
//  2) 真实跑一次创作（默认开启，SKIP_LIVE_RUN=1 可跳过）：点「开始」后，
//     画布必须出现节点（验证 WS 推送 或 轮询兜底生效，不再"半天没反应"）。
//
// 断言失败 → 退出码非 0；全部通过 → 打印 CREATIVE_SCRIPT_SCOPE_OK。
import { chromium } from 'playwright'
import path from 'path'
import fs from 'fs'

const BASE = 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:7788/api/v1'
const EVIDENCE = path.join('docs', 'evidence')
const LIVE_THEME = '测试：雨夜便利店里的一次偶遇'
const LONG = 240000
const SKIP_LIVE_RUN = !!process.env.SKIP_LIVE_RUN

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPCache: true, ignoreHTTPSErrors: true })
const page = await ctx.newPage()
const fail = (msg) => { console.log('FAIL:', msg); process.exitCode = 1 }
const step = (msg) => console.log('· ' + msg)
let liveSid = null

try {
  if (!fs.existsSync(EVIDENCE)) fs.mkdirSync(EVIDENCE, { recursive: true })

  // ---------------------------------------------------------------
  // 1) 找一个「剧本 scope」的已完成会话（产出节点 title=剧本结构）
  // ---------------------------------------------------------------
  const listRes = await page.request.get(API + '/creative/session/list?status=&limit=30')
  if (!listRes.ok()) fail('会话列表请求失败 HTTP ' + listRes.status())
  // 注意：后端返回信封 {code,data,...}，data 里才是 items（api.js 的 get() 已解包，裸 request 要自己取）
  const list = (await listRes.json()) || {}
  const sessions = ((list.data || list).items) || []
  if (!sessions.length) fail('后端没有任何创作会话，无法验证剧本卡')

  let scriptSession = null
  let scriptTitle = ''
  for (const s of sessions) {
    const d = await page.request.get(API + '/creative/session/' + s.session_id)
    if (!d.ok()) continue
    const body = (await d.json()) || {}
    const sess = (body.data || body).session || {}
    const nodes = sess.nodes || []
    const outNode = nodes.find((n) => n.node_type === '提示词产出' && n.title === '剧本结构')
    if (outNode) {
      scriptSession = sess
      scriptTitle = sess.title || ''
      break
    }
  }
  if (!scriptSession) fail('未找到产出「剧本结构」节点的会话（剧本 scope 未落库？）')
  else step('script session: ' + scriptSession.session_id + ' title=' + scriptTitle)

  // ---------------------------------------------------------------
  // 2) 打开该会话，验证剧本卡渲染
  // ---------------------------------------------------------------
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  const curTitle = await page.locator('.wb-title input, .wb-title').first().inputValue().catch(() => '')
  if (!scriptTitle || (curTitle && curTitle !== scriptTitle)) {
    await page.locator('.wb-top .wb-btn', { hasText: '会话库' }).first().click()
    await page.locator('.wb-lib').waitFor({ state: 'visible', timeout: 10000 })
    await page.locator('.lib-item', { hasText: scriptTitle }).first().click()
  }
  await page.locator('.wb-output').waitFor({ state: 'visible', timeout: 30000 })
  await page.screenshot({ path: path.join(EVIDENCE, 'creative_script_scope_01.png') })

  // 2.1 卡片标题必须是「剧本卡」而不是「画面卡」
  const outHead = (await page.locator('.out-head h4').first().innerText()).trim()
  if (!/剧本卡/.test(outHead)) fail('成品卡标题应为「剧本卡」，实际：' + outHead)
  else step('card title: ' + outHead)

  // 2.2 梗概（logline）必须可见
  const logline = await page.locator('.out-logline').first().innerText().catch(() => '')
  if (!logline || !logline.trim()) fail('剧本卡未渲染梗概（.out-logline 为空）')
  else step('logline: ' + logline.trim().slice(0, 40) + '…')

  // 2.3 起承转合 / 分场块至少出现一个
  const heads = await page.locator('.out-block .ob-h').allInnerTexts()
  if (!heads.some((t) => /起承转合/.test(t))) {
    fail('剧本卡缺少「起承转合」块，实际块标题：' + heads.join('|'))
  } else {
    step('script blocks: ' + heads.join(' | '))
  }

  // 2.4 反向断言：不能出现图像提示词卡（.out-en）
  const enCount = await page.locator('.out-en').count()
  if (enCount > 0) fail('剧本 scope 仍渲染了英文提示词块（.out-en），scope 分流未生效')
  else step('image prompt block absent: ok')

  // 2.5 画布必须出现「剧本结构」节点
  const nodeTexts = await page.locator('.wb-node').allInnerTexts()
  if (!nodeTexts.some((t) => /剧本结构/.test(t))) {
    fail('画布缺少「剧本结构」节点，实际节点：' + nodeTexts.join('|').slice(0, 200))
  } else {
    step('canvas has 剧本结构 node')
  }

  // ---------------------------------------------------------------
  // 3) 真实跑一次创作：点开始后画布必须出现节点（防"半天没反应"回归）
  // ---------------------------------------------------------------
  if (!SKIP_LIVE_RUN) {
    await page.locator('.wb-btn', { hasText: '新创作' }).first().click()
    await page.locator('.chat-area').first().fill(LIVE_THEME)
    const goBtn = page.locator('.chat-send', { hasText: '开始创作' }).first()
    await goBtn.click()
    step('clicked 开始 with theme: ' + LIVE_THEME)

    // 画布出现第一个节点即证明"点了有反应"（WS 或轮询兜底）
    await page.locator('.wb-node').first().waitFor({ state: 'visible', timeout: LONG })
    const n1 = await page.locator('.wb-node').count()
    step('canvas nodes during run: ' + n1)
    if (n1 < 1) fail('创作开始后画布仍未出现任何节点')

    // 等终态：成品卡出现（或明确失败/中断提示）
    await page.locator('.wb-output').waitFor({ state: 'visible', timeout: LONG })
    await page.screenshot({ path: path.join(EVIDENCE, 'creative_script_scope_02_live.png') })
    const st = (await page.locator('.wb-status').first().innerText().catch(() => '')).trim()
    step('live run status: ' + st)
    if (/失败|中断/.test(st)) fail('真实创作未正常完成，状态=' + st)

    // 记录并清理本次测试会话
    const after = await page.request.get(API + '/creative/session/list?status=&limit=5')
    const afterBody = (await after.json()) || {}
    const afterItems = ((afterBody.data || afterBody).items) || []
    if (afterItems.length) liveSid = afterItems[0].session_id
  } else {
    step('SKIP_LIVE_RUN=1，跳过真实创作验证')
  }
} catch (e) {
  fail('exception: ' + (e && e.message ? e.message : e))
} finally {
  if (liveSid) {
    const r = await page.request.delete(API + '/creative/session/' + liveSid)
    step('cleanup live session ' + liveSid + ': HTTP ' + r.status())
  }
}

await browser.close()
if (process.exitCode) console.log('CREATIVE_SCRIPT_SCOPE_FAIL')
else console.log('CREATIVE_SCRIPT_SCOPE_OK')

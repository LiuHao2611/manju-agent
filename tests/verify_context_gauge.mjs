// -*- coding: utf-8 -*-
/**
 * 上下文使用指示器（顶栏徽标 + 本会话 Tab 进度条）验收。
 *
 * 依据 docs/创意工坊_对话记忆与上下文工程_设计与改造手册.md §6.1 / P2-1：
 *   「前端看得到上下文用了多少 / 还剩多少」+ 超预算自动压缩可观测。
 *
 * 校验：
 *  1. 顶栏「🧠 记忆」按钮带用量徽标（百分比）；
 *  2. 打开面板 → 本会话 Tab 显示进度条与「已用 / 预算 上下文已使用」；
 *  3. 数值自洽：百分比 == 已用/预算（读后端 /creative/session/{sid}/context 交叉验证）；
 *  4. 剩余量 == 预算 - 已用；
 *  5. 分级配色：人为把预算调到很小 → danger 态（进度条封顶 100% 不溢出）；
 *  6. 前端无 JS 运行时错误。
 *
 * 运行：node tests/verify_context_gauge.mjs
 */
import { chromium } from 'playwright'

const BASE = process.env.BASE || 'http://localhost:8099'
const API = process.env.API || 'http://localhost:7788/api/v1'
let browser
let failed = 0
const okFlags = []

function check(name, cond, extra) {
  if (cond) { okFlags.push(name); console.log('  ✓', name) }
  else { failed++; console.log('  ✗', name, extra !== undefined ? '→ ' + extra : '') }
}

async function main() {
  browser = await chromium.launch()
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true })
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(String(e)))
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })

  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })

  // ---- 1. 底部输入栏右上角的进度圈 ----
  const ring = page.locator('.wb-chat .ctx-ring')
  await ring.first().waitFor({ state: 'visible', timeout: 15000 })
  check('底部输入栏右上角存在进度圈', await ring.first().isVisible())
  const ringBox = await ring.first().boundingBox()
  const chatBox = await page.locator('.wb-chat').first().boundingBox()
  check('进度圈位于输入栏右上角（右上象限）',
    !!ringBox && !!chatBox &&
    ringBox.x + ringBox.width > chatBox.x + chatBox.width * 0.6 &&
    ringBox.y < chatBox.y + chatBox.height * 0.5,
    JSON.stringify({ ringBox, chatTop: chatBox && chatBox.y }))
  const ringTxt = (await page.locator('.wb-chat .ctx-ring .cr-num').first().textContent() || '').trim()
  check('圈心为百分比数字', /^\d+%$/.test(ringTxt), ringTxt)
  // 默认（不触摸）详情不可见
  check('默认只显示圈不显示详情', !(await page.locator('.wb-chat .ctx-ring .cr-tip').first().isVisible()))
  // 悬停显示详情
  await ring.first().hover()
  await page.waitForTimeout(300)
  check('悬停显示用量详情', await page.locator('.wb-chat .ctx-ring .cr-tip').first().isVisible())
  const tipTxt = (await page.locator('.wb-chat .ctx-ring .cr-tip b').first().textContent() || '').trim()
  check('详情含「已使用」与已用/预算', /上下文已使用/.test(tipTxt) && /\//.test(tipTxt), tipTxt)
  // 点击圈 → 打开记忆面板并落在「本会话」Tab
  await page.mouse.move(10, 10) // 先移开让 tip 收起
  await page.waitForTimeout(200)
  await ring.first().click()
  await page.locator('.mem-dlg').waitFor({ state: 'visible', timeout: 5000 })
  check('点击进度圈打开记忆面板', await page.locator('.mem-dlg').isVisible())
  check('面板落在「本会话」Tab', await page.locator('.mem-session').isVisible())
  await page.locator('.mem-head .wb-btn', { hasText: '✕' }).click()
  await page.waitForTimeout(300)

  // ---- 2. 打开面板 → 本会话 Tab ----
  await page.locator('.wb-btn.mem').first().click()
  await page.locator('.mem-dlg').waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.mem-tabs button', { hasText: '本会话' }).click()
  const gauge = page.locator('.ms-gauge')
  await gauge.waitFor({ state: 'visible', timeout: 5000 })
  check('本会话 Tab 渲染上下文指示器', await gauge.isVisible())

  // ---- 3/4. 数值自洽（与后端交叉验证）----
  const shown = await page.evaluate(() => {
    const g = document.querySelector('.ms-gauge')
    if (!g) return null
    const pct = (g.querySelector('.msg-top b') || {}).textContent || ''
    const txt = (g.querySelector('.msg-text') || {}).textContent || ''
    const remain = (g.querySelector('.msg-remain') || {}).textContent || ''
    const bar = g.querySelector('.msg-bar i')
    return { pct: (pct || '').trim(), txt: (txt || '').trim(), remain: (remain || '').trim(),
             barWidth: bar ? bar.style.width : '' }
  })
  console.log('   指示器读数:', JSON.stringify(shown))
  check('指示器显示「已用 / 预算 上下文已使用」',
    !!shown && /上下文已使用/.test(shown.txt) && /\//.test(shown.txt), shown && shown.txt)

  // K/M 紧凑格式：125.5K / 192K
  const nums = (shown && shown.txt.match(/([\d.]+)([KM]?)\s*\/\s*([\d.]+)([KM]?)/)) || null
  check('已用/预算为紧凑数字格式', !!nums, shown && shown.txt)
  const toNum = (v, u) => parseFloat(v) * (u === 'K' ? 1000 : u === 'M' ? 1e6 : 1)
  const used = nums ? toNum(nums[1], nums[2]) : NaN
  const budget = nums ? toNum(nums[3], nums[4]) : NaN
  const pct = parseFloat((shown && shown.pct) || 'NaN')
  check('预算 > 0', budget > 0, budget)
  check('百分比与已用/预算一致（±1）',
    Math.abs(pct - (used * 100 / budget)) <= 1,
    `pct=${pct} used=${used} budget=${budget}`)
  const remainN = parseFloat(((shown && shown.remain) || '').replace(/[^\d.]/g, ''))
  check('剩余量 ≈ 预算 - 已用（±5%）',
    Math.abs(remainN * (shown && /K/.test(shown.remain) ? 1000 : 1) - (budget - used)) <= budget * 0.05,
    `remain=${shown && shown.remain} expect≈${budget - used}`)
  check('进度条宽度 = 百分比（封顶100%）',
    !!shown && parseFloat(shown.barWidth) === Math.min(100, pct),
    shown && shown.barWidth)

  // ---- 5. 分级配色：把预算调小 → 必为 danger 且进度条封顶 100 ----
  const sid = await page.evaluate(async () => {
    // 从页面现有会话中取一个（会话库首个或当前会话）
    try {
      const r = await fetch('/api/v1/creative/session/list?status=&limit=5', { credentials: 'include' })
      const j = await r.json()
      const items = (j && (j.data && j.data.items || j.items)) || []
      return items.length ? items[0].session_id : null
    } catch (e) { return null }
  })
  if (sid) {
    const r = await page.evaluate(async (sid) => {
      const res = await fetch(`/api/v1/creative/session/${sid}/context`)
      return await res.json()
    }, sid)
    const st = (r && r.data && r.data.stats) || (r && r.stats) || {}
    console.log('   后端 stats:', JSON.stringify(st))
    check('后端返回 max_context_tokens', !!st.max_context_tokens, st.max_context_tokens)
    check('后端返回 used_pct 且在 0~100',
      typeof st.used_pct === 'number' && st.used_pct >= 0 && st.used_pct <= 100, st.used_pct)
    check('后端返回 remaining 且非负',
      typeof st.remaining === 'number' && st.remaining >= 0, st.remaining)
    // 前端显示与后端一致（同一次会话）
    if (typeof st.used_pct === 'number' && st.session_id === sid) {
      check('前端进度圈与后端 used_pct 一致（±1）',
        Math.abs(pct - st.used_pct) <= 1 || Math.abs(parseInt(ringTxt) - st.used_pct) <= 1,
        `ui=${ringTxt} api=${st.used_pct}`)
    }
  } else {
    check('后端返回 max_context_tokens', false, '未取到会话')
    check('后端返回 used_pct 且在 0~100', false, '未取到会话')
    check('后端返回 remaining 且非负', false, '未取到会话')
  }

  // 关闭面板
  await page.locator('.mem-head .wb-btn', { hasText: '✕' }).click()
  await page.waitForTimeout(300)

  // ---- 6. 超预算 danger 态：mock 高占用，验证变色 + 进度条封顶 100% 不溢出 ----
  await page.route('**/api/v1/creative/session/*/context', async (route) => {
    const res = await route.fetch()
    try {
      const body = await res.json()
      const st = (body.data || {}).stats
      if (st) {
        st.max_context_tokens = 1000
        st.tokens_est = 5000          // 500% 占用 → 必须封顶 100
        st.remaining = 0
        st.used_pct = 100
        st.overflow = 4000
      }
      await route.fulfill({ response: res, json: body })
    } catch (e) {
      await route.continue()
    }
  })
  await page.reload({ waitUntil: 'networkidle' })
  await page.locator('.wb-btn.mem').first().click()
  await page.locator('.mem-dlg').waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.mem-tabs button', { hasText: '本会话' }).click()
  await page.locator('.ms-gauge').waitFor({ state: 'visible', timeout: 5000 })
  await page.waitForTimeout(300)
  const danger = await page.evaluate(() => {
    const g = document.querySelector('.ms-gauge')
    const bar = g && g.querySelector('.msg-bar i')
    const ringEl = document.querySelector('.wb-chat .ctx-ring')
    const fg = ringEl && ringEl.querySelector('.cr-fg')
    return {
      cls: g ? g.className : '',
      pct: g ? ((g.querySelector('.msg-top b') || {}).textContent || '').trim() : '',
      barWidth: bar ? bar.style.width : '',
      foot: g ? ((g.querySelector('.msg-foot') || {}).textContent || '').trim() : '',
      ringCls: ringEl ? ringEl.className : '',
      ringNum: ringEl ? ((ringEl.querySelector('.cr-num') || {}).textContent || '').trim() : '',
      ringOffset: fg ? fg.getAttribute('stroke-dashoffset') : '',
    }
  })
  console.log('   danger 态:', JSON.stringify(danger))
  check('超预算时指示器进入 danger 态', /danger/.test(danger.cls), danger.cls)
  check('超预算时进度条封顶 100% 不溢出', danger.barWidth === '100%', danger.barWidth)
  check('超预算时提示「即将触发自动压缩」', /即将|自动压缩/.test(danger.foot), danger.foot)
  check('进度圈同步为 danger 色', /danger/.test(danger.ringCls), danger.ringCls)
  check('进度圈 100% 时圆环闭合（offset≈0）',
    danger.ringOffset !== '' && Math.abs(parseFloat(danger.ringOffset)) < 1, danger.ringOffset)
  await page.locator('.mem-head .wb-btn', { hasText: '✕' }).click().catch(() => {})

  const realErrors = errors.filter((e) => !/favicon|404|net::ERR/.test(e))
  check('前端无 JS 运行时错误', realErrors.length === 0, realErrors.slice(0, 2))

  // 先注销 mock 路由，避免关闭浏览器时 in-flight 请求在 route 回调里抛未捕获异常
  await page.unrouteAll({ behavior: 'ignoreErrors' })
  await browser.close()
  console.log('\n' + (failed ? 'FAILED ' + failed : 'CONTEXT_GAUGE_OK') + ' (' + okFlags.length + ' checks)')
  process.exit(failed ? 1 : 0)
}

main().catch((e) => { console.error(e); process.exit(2) })

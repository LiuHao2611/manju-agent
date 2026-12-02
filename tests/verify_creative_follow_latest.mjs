// 创意工坊·思考流「自动跟随最新」验证 + 会话标题自动填充（2026-09-10 二次修复）
//
// 用户反馈"思考流自动跟随最新还是存在（没处理好）"。本测试覆盖两点：
//   1) 真实跑一次创作（best-effort）：生成期间采样，断言外层 .wb-center 始终贴底、
//      且「📌 跟随最新」按钮不在"生成进行中"出现（= followLatest 未被误关）。
//   2) 确定性规模化验证（不依赖 LLM 额度）：直接向 .think-list 注入大量内容模拟长流式，
//      断言 ResizeObserver 每次都把外层钉在底部（这是滞后修复的真正机制，环境无关）。
//
// 标题：结束后断言被自动填充为「首次意图解析简要」，≤10 字、不再是「未命名创作」。
// 跑完自动删除本次测试会话。失败 → 退出码非 0；全过 → 打印 CREATIVE_FOLLOW_LATEST_OK。
import { chromium } from 'playwright'
import path from 'path'
import fs from 'fs'

const BASE = 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:7788/api/v1'
const EVIDENCE = path.join('docs', 'evidence')
const THEME = '雨夜便利店里躲雨的少女'
const LIMIT_MS = 300000

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPCache: true })
const page = await ctx.newPage({ viewport: { width: 1280, height: 960 } })
const fail = (m) => { console.log('FAIL:', m); process.exitCode = 1 }
const warn = (m) => console.log('WARN:', m)
const step = (m) => console.log('· ' + m)
let sid = null

async function probe(page) {
  return page.evaluate(() => {
    const box = document.querySelector('.think-list')
    const outer = box && box.closest('.wb-center')
    const info = (el) => el ? { top: Math.round(el.scrollTop), h: el.scrollHeight, ch: el.clientHeight } : null
    const nearBottom = (el) => {
      if (!el) return true
      if (el.scrollHeight <= el.clientHeight + 2) return true // 不可滚 → 无需跟随
      return (el.scrollHeight - el.scrollTop - el.clientHeight) < 60
    }
    const statusEl = document.querySelector('.wb-status')
    const status = statusEl ? statusEl.innerText.trim() : ''
    const running = /生成中|进行中|流式|思考|输出中|运行中/.test(status)
    return {
      inner: info(box), outer: info(outer),
      innerAtBottom: nearBottom(box), outerAtBottom: nearBottom(outer),
      followBtn: !!document.querySelector('.follow-btn'),
      thinkCount: document.querySelectorAll('.think').length,
      status, running,
      lastText: (document.querySelector('.think:last-of-type .th-summary') || {}).innerText || '',
    }
  })
}

try {
  if (!fs.existsSync(EVIDENCE)) fs.mkdirSync(EVIDENCE, { recursive: true })

  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  await page.locator('.wb-btn', { hasText: '新创作' }).first().click()
  await page.locator('.chat-area').first().waitFor({ state: 'visible', timeout: 15000 })

  const r0 = await page.request.get(API + '/creative/session/list?status=&limit=3')
  const b0 = await r0.json()
  sid = (((b0.data || b0).items) || [])[0]?.session_id
  step('new session: ' + sid)

  await page.locator('.chat-area').first().fill(THEME)
  await page.locator('.chat-send').first().click()
  step('started real creation (theme: ' + THEME + ')')

  // ── Phase 1：真实生成采样（best-effort，环境额度受限时仅作参考） ──
  const t0 = Date.now()
  let samples = 0, okSamples = 0, followBtnWhileRunning = 0, maxThink = 0
  let lastProbe = null, envLimited = false
  while (Date.now() - t0 < LIMIT_MS) {
    const p = await probe(page)
    lastProbe = p
    if (p.thinkCount > 0) {
      samples++
      if (p.innerAtBottom && p.outerAtBottom) okSamples++
      else console.log('  NOT-AT-BOTTOM sample:', JSON.stringify(p))
      if (p.followBtn && p.running) followBtnWhileRunning++
      maxThink = Math.max(maxThink, p.thinkCount)
    }
    const done = /已完成|中断|失败/.test(p.status)
    if (done) {
      if (/中断|失败/.test(p.status) && /429|额度|SetLimit|limit/i.test(p.status + p.lastText)) envLimited = true
      break
    }
    await page.waitForTimeout(400)
  }
  step(`Phase1 samples=${samples} atBottom=${okSamples} followBtnWhileRunning=${followBtnWhileRunning} maxThink=${maxThink}`)
  if (lastProbe) step('last probe: ' + JSON.stringify(lastProbe))
  if (envLimited) warn('真实生成因在线模型额度(429)提前中断，Phase1 样本偏少——以 Phase2 确定性验证为准')

  if (samples >= 2) {
    if (okSamples / samples < 0.9) fail(`思考流未持续跟随底部：仅 ${okSamples}/${samples} 次采样在底部`)
    else step('思考流生成期间持续跟随底部 ✓')
  } else if (!envLimited) {
    fail('有效采样过少（' + samples + '）')
  }
  if (followBtnWhileRunning) fail('生成进行中出现了「📌 跟随最新」按钮（followLatest 被误关闭）')
  else step('跟随状态未被误关 ✓')
  if (lastProbe && !(lastProbe.innerAtBottom && lastProbe.outerAtBottom)) {
    fail('生成结束时未停在底部：' + JSON.stringify(lastProbe))
  }
  await page.screenshot({ path: path.join(EVIDENCE, 'wb_follow_latest.png') })

  // ── Phase 2：确定性规模化验证（注入长内容，验证跟随泵把「内层 .think-list」钉在底部，环境无关） ──
  // 本布局下 .think-list 自身是唯一滚动容器（输入栏钉栏底），wb-center 不滚；
  // 生成结束后 followLatest=false、泵已停，故先点「📌 跟随最新」重启跟随，再注入长内容模拟流式。
  step('Phase2: 重启跟随并注入长内容，验证内层 .think-list 始终贴底')
  // 生成「中断/失败」会弹 confirm.alertError 告警弹窗（.cd-box），它盖在页面上会拦截对
  // 「📌 跟随最新」的点击——真实用户会先关弹窗再点按钮，测试也须先关闭。
  const dlg = page.locator('.cd-box').first()
  if (await dlg.count()) {
    await dlg.locator('button').first().click().catch(() => {})
    step('已关闭告警弹窗')
  }
  const fb = page.locator('.follow-btn').first()
  if (await fb.count()) {
    await fb.click()
    await page.waitForTimeout(400) // 等 Vue 把 followLatest 置真并移除按钮（异步 DOM 更新）
    // 断言确实进入跟随态（按钮消失 = followLatest 被置真）
    if (await fb.count()) fail('点击「📌 跟随最新」后按钮仍在（followLatest 未被置真，可能被弹窗遮挡）')
    step('已点击「📌 跟随最新」重启跟随')
  }
  const growth = await page.evaluate(async () => {
    const box = document.querySelector('.think-list')
    const N = 30
    let worst = 0
    for (let i = 0; i < N; i++) {
      const d = document.createElement('div')
      d.className = 'think'
      d.style.height = '480px'
      d.style.background = '#161616'
      d.style.margin = '4px 0'
      d.textContent = 'stream chunk ' + i
      box.appendChild(d)
      // 等两帧：rAF 跟随泵应已把内层滚到底
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
      const off = box.scrollHeight - box.scrollTop - box.clientHeight
      if (off > worst) worst = off
    }
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
    const finalOff = box.scrollHeight - box.scrollTop - box.clientHeight
    return { worst, finalOff, scrollHeight: box.scrollHeight, clientHeight: box.clientHeight, followBtn: !!document.querySelector('.follow-btn') }
  })
  step('growth: ' + JSON.stringify(growth))
  if (growth.worst > 40) fail('注入长内容时内层曾偏离底部 ' + Math.round(growth.worst) + 'px（跟随滞后复发）')
  else step('注入长内容期间内层始终贴底 ✓（worst=' + Math.round(growth.worst) + 'px）')
  if (growth.finalOff > 40) fail('注入结束后未停在底部：' + JSON.stringify(growth))
  if (growth.followBtn) fail('注入长内容后误出现「📌 跟随最新」按钮（followLatest 被误关）')
  else step('长内容注入后跟随状态正常 ✓')

  // ── 标题自动填充断言 ──
  const rs = await page.request.get(API + '/creative/session/' + sid)
  const bs = await rs.json()
  const sess = ((bs.data || bs).session) || {}
  const title = (sess.title || '').trim()
  step('session title: ' + JSON.stringify(title))
  if (!title || title === '未命名创作') fail('会话标题未被自动填充，仍是默认值')
  else if ([...title].length > 10) fail('会话标题超过 10 字：' + title + '（' + [...title].length + '）')
  else step('标题自动填充 ✓（' + [...title].length + ' 字）')
} catch (e) {
  fail('exception: ' + (e && e.message ? e.message : e))
} finally {
  if (sid) {
    const d = await page.request.delete(API + '/creative/session/' + sid)
    step('cleanup session ' + sid + ': HTTP ' + d.status())
  }
}

await browser.close()
if (process.exitCode) console.log('CREATIVE_FOLLOW_LATEST_FAIL')
else console.log('CREATIVE_FOLLOW_LATEST_OK')

// 验收：创意工坊「成品 Markdown 查看侧边栏」（2026-09-28 用户需求）
//   需求原文：「JSON文件无法直观查看剧本，改成md格式文件，页面再内置一个md文件查看
//   可折叠展开的侧边栏，展开不影响原有页面长宽高，类似弹窗。」
//   追加（2026-09-28 用户反馈）：「你忘了适配深浅色主题」→ 深/浅两主题都要跑全量断言。
//
// 每个主题（dark / light）各跑一遍，判定（全部为机器断言，任一失败 → exit 1）：
//   T1. 会话库中确定性挑一个「含成品文件实体」的会话并载入（不靠随机点，保证可重复）
//   T2. 成品卡上有「📖 查看」按钮，点击后出现浮层抽屉
//   T3. 抽屉内容为 **Markdown 渲染结果**（含 h1/二级标题/正文块，且不含 JSON 原文）
//   T4. 【主题适配】抽屉背景**不透明**且深浅色各自正确（暗色=深色面 / 浅色=白色面），
//       标题/引用/粗体/代码块前景色随主题翻转（回归：浮层曾继承不到 --s-* 调色板）
//   T5. 展开前后 .workbench / .wb-body / .wb-center 的 clientWH 与位置 **完全不变**
//   T6. 「⇔ 宽」预设切换生效（520 / 半屏两档）且仍不影响页面布局
//   T6b. 左缘拖拽调宽：跟手（宽=视口-指针x）、上限=视口半屏、下限 320、localStorage 持久化
//   T7. Esc / 点遮罩 / ✕ 三种关闭方式都生效，关闭后布局与初始一致
//   T8. 无页面 JS 错误、无失败请求
//
// 只读验收：不触发任何模型调用、不写库、不改业务数据。可重复运行。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
function assert(cond, msg) { if (!cond) throw new Error('ASSERT FAIL: ' + msg) }
const log = (...a) => console.log(...a)

// ---- 用后端 API 确定性挑目标会话（与前端 promptNode 同语义：最后一个「提示词产出」节点）----
async function pickTarget(page) {
  return page.evaluate(async () => {
    const list = await (await fetch('/api/v1/creative/session/list?status=&limit=50')).json()
    const items = (list.data && list.data.items) || []
    for (const s of items) {
      const d = await (await fetch('/api/v1/creative/session/' + s.session_id)).json()
      const sess = (d.data && d.data.session) || {}
      const nodes = (sess.nodes || []).slice().sort((a, b) => (a.seq || 0) - (b.seq || 0))
      for (const n of nodes.reverse()) {
        if (n.node_type !== '提示词产出') continue
        let snap = n.content_snapshot
        if (typeof snap === 'string') { try { snap = JSON.parse(snap) } catch { snap = null } }
        if (!snap || !snap.file_entity_id) continue
        const sc = snap.scope || 'image'
        const ok = (sc === 'image' && (snap.prompt_en || snap.prompt_zh || (snap.groups || []).length))
          || (sc === 'script' && (snap.logline || (snap.scenes || []).length || (snap.beats || []).length))
          || (sc === 'plan' && (snap.logline || (snap.shots || []).length))
        if (ok) return { sid: s.session_id, title: s.title, oid: snap.file_entity_id }
      }
    }
    return null
  })
}

// ---- 载入目标会话（幂等：已在目标会话则跳过导航）----
async function openSessionWithOutput(page, target) {
  const curOid = async () => {
    const t = await page.locator('.wb-output .out-file').first().innerText().catch(() => '')
    const m = t.match(/co_[0-9a-f]+/)
    return m ? m[0] : ''
  }
  if ((await curOid()) === target.oid) return
  await page.locator('button', { hasText: '会话库' }).first().click()
  await page.waitForSelector('.wb-lib .lib-item', { timeout: 6000 })
  const items = page.locator('.wb-lib .lib-item')
  let clicked = false
  for (let i = 0, n = await items.count(); i < n; i++) {
    const t = (await items.nth(i).locator('.li-title').innerText()).trim()
    if (t === target.title) { await items.nth(i).click(); clicked = true; break }
  }
  if (!clicked) {   // 标题不在首屏 → 用库内搜索
    await page.fill('.wb-lib .lib-search', target.title)
    await page.waitForTimeout(800)
    for (let i = 0, n = await items.count(); i < n; i++) {
      const t = (await items.nth(i).locator('.li-title').innerText()).trim()
      if (t === target.title) { await items.nth(i).click(); clicked = true; break }
    }
  }
  assert(clicked, `会话库中找不到标题「${target.title}」`)
  await page.waitForFunction(
    (oid) => { const el = document.querySelector('.wb-output .out-file'); return !!el && el.innerText.includes(oid) },
    target.oid, { timeout: 10000 })
}

// ---- 布局基线（浮层是 position:fixed，展开前后页面尺寸必须逐字节一致）----
async function layoutSnapshot(page) {
  return page.evaluate(() => {
    const g = (sel) => {
      const el = document.querySelector(sel)
      if (!el) return null
      const r = el.getBoundingClientRect()
      return { cw: el.clientWidth, ch: el.clientHeight, rw: Math.round(r.width), rh: Math.round(r.height), x: Math.round(r.x), y: Math.round(r.y) }
    }
    return { wb: g('.workbench'), body: g('.wb-body'), center: g('.wb-center') }
  })
}
const sameLayout = (a, b) => JSON.stringify(a) === JSON.stringify(b)

// ---- 计算样式取样（主题适配断言用）----
async function drawerComputed(page) {
  return page.evaluate(() => {
    const cs = (el) => { const s = getComputedStyle(el); return {
      bg: s.backgroundColor, color: s.color,
      borderLeft: s.borderLeftColor, borderBottom: s.borderBottomColor,
    } }
    const pick = (sel) => { const el = document.querySelector(sel); return el ? cs(el) : null }
    const rgb = (c) => (c || '').match(/\d+/g)?.slice(0, 3).map(Number) || null
    const lum = (c) => { const v = rgb(c); return v ? (0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]) / 255 : null }
    const d = pick('.mdv-drawer')
    return {
      drawer: d,
      drawerLum: lum(d && d.bg),
      h1: pick('.mdv-h1'),
      quote: pick('.mdv-quote'),
      code: pick('.mdv-code'),
      head: pick('.mdv-head'),
      opaque: d ? (d.bg.startsWith('rgb(') && !d.bg.startsWith('rgba(')) : false,
    }
  })
}

const browser = await chromium.launch()
try {
  for (const theme of ['dark', 'light']) {
    log(`========== 主题 ${theme} ==========`)
    const ctx = await browser.newContext({ ignoreHTTPCache: true, viewport: { width: 1440, height: 900 } })
    const page = await ctx.newPage()
    await page.addInitScript((m) => {
      localStorage.setItem('wn_settings', JSON.stringify({ theme: m }))
    }, theme)
    const errors = []
    const netBad = []
    page.on('pageerror', (e) => errors.push(String(e)))
    page.on('console', (m) => { if (m.type() === 'error') errors.push('console: ' + m.text()) })
    page.on('requestfailed', (r) => netBad.push(`FAILED ${r.failure()?.errorText} ${r.url()}`))
    page.on('response', (r) => {
      if (r.url().includes('/output/') && r.url().includes('/file') && r.status() >= 400) {
        netBad.push(`HTTP ${r.status()} ${r.url()}`)
      }
    })

    await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
    await page.waitForTimeout(1200)

    // T1
    const target = await pickTarget(page)
    assert(target, `[${theme}] 会话库里没有任何「含成品文件实体」的会话，无法验收`)
    log(`✓ [${
      theme}] 目标会话 ${target.sid}「${target.title}」 成品 ${target.oid}.md`)

    // T1b 载入
    await openSessionWithOutput(page, target)
    log(`✓ [${theme}] 已载入目标会话，成品卡标注 ${target.oid}.md`)

    // T2 展开成品卡 → 出现「📖 查看」
    const openBtn = page.locator('button:has-text("📖 查看")').first()
    if (!(await openBtn.isVisible().catch(() => false))) {
      await page.locator('.wb-output .out-toggle').first().click()
      await page.waitForTimeout(400)
    }
    assert(await openBtn.isVisible(), `[${theme}] 成品卡展开后仍看不到「📖 查看」按钮`)

    // T5 基线
    const before = await layoutSnapshot(page)
    assert(before.wb && before.body && before.center, `[${theme}] 布局基线测量失败`)

    // T2+T3 打开抽屉（确定性等待）
    const openDrawer = async () => {
      await openBtn.click()
      await page.waitForSelector('.mdv-drawer', { timeout: 6000 })
      await page.waitForSelector('.mdv-body', { timeout: 15000 })
    }
    await openDrawer()
    assert(await page.locator('.mdv-mask').isVisible(), `[${theme}] 遮罩层未显示`)
    assert((await page.locator('.mdv-loading').count()) === 0,
      `[${theme}] 抽屉仍在加载中｜net=${JSON.stringify(netBad)}｜err=${errors.slice(-3).join(' | ')}`)

    // T3 Markdown 渲染
    const h1 = (await page.locator('.mdv-h1').first().innerText()).trim()
    const h2n = await page.locator('.mdv-h2').count()
    const blocks = await page.locator('.mdv-body .mdv-p, .mdv-body .mdv-li, .mdv-body .mdv-quote').count()
    const bodyText = await page.locator('.mdv-body').innerText()
    const oidText = (await page.locator('.mdv-oid').innerText()).trim()
    assert(h1.length > 0, `[${theme}] Markdown 一级标题为空`)
    assert(h2n > 0, `[${theme}] Markdown 无任何二级标题（# 分节）`)
    assert(blocks > 0, `[${theme}] Markdown 正文块为 0`)
    assert(!/^\{[\s\S]*"(logline|scope)"/.test(bodyText.trim()), `[${theme}] 抽屉里显示的是 JSON 原文`)
    assert(!bodyText.includes('{"'), `[${theme}] 抽屉里含 JSON 花括号原文`)
    assert(oidText === target.oid + '.md', `[${theme}] 文件名标注应为 ${target.oid}.md，实为「${oidText}」`)
    log(`✓ [${theme}] 渲染 Markdown：h1=「${h1}」 h2×${h2n} 正文块×${blocks}`)

    // T4 主题适配（回归：浮层曾继承不到 --s-* 调色板 → 背景透明）
    const dc = await drawerComputed(page)
    assert(dc.opaque, `[${theme}] 抽屉背景不透明（实为「${dc.drawer.bg}」）—— 主题变量未生效`)
    if (theme === 'dark') {
      assert(dc.drawerLum !== null && dc.drawerLum < 0.2, `[${theme}] 暗色主题抽屉背景应为深色面（亮度 ${dc.drawerLum}）`)
    } else {
      assert(dc.drawerLum !== null && dc.drawerLum > 0.85, `[${theme}] 浅色主题抽屉背景应为白色面（亮度 ${dc.drawerLum}）`)
    }
    const bodyLum = (() => {
      const v = (dc.drawer.color.match(/\d+/g) || []).slice(0, 3).map(Number)
      return v.length === 3 ? (0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]) / 255 : null
    })()
    assert(bodyLum !== null, `[${theme}] 正文颜色解析失败`)
    if (theme === 'dark') assert(bodyLum > 0.7, `[${theme}] 暗色主题正文应为浅色（亮度 ${bodyLum}）`)
    else assert(bodyLum < 0.3, `[${theme}] 浅色主题正文应为深色（亮度 ${bodyLum}）`)
    // 引用块必须有可见背景与左边框（透明 = 变量未生效）
    assert(dc.quote && !/rgba\(0, 0, 0, 0\)/.test(dc.quote.bg), `[${theme}] 引用块背景透明 —— 主题变量未生效`)
    log(`✓ [${theme}] 主题适配：抽屉背景亮度 ${dc.drawerLum.toFixed(2)} / 正文亮度 ${bodyLum.toFixed(2)} / 引用块有底色`)

    // T5 布局不变量
    const during = await layoutSnapshot(page)
    assert(sameLayout(during, before),
      `[${theme}] 展开侧边栏后页面布局变化！\n before=${JSON.stringify(before)}\n during=${JSON.stringify(during)}`)
    log(`✓ [${theme}] 展开前后页面尺寸位置完全一致（不影响页面长宽高）`)

    // T6 宽/窄切换（⇔ = 520/半屏 两档预设）
    const VW = 1440
    const half = Math.floor(VW / 2)
    const drawerW = () => page.locator('.mdv-drawer').boundingBox().then((b) => Math.round(b.width))
    // 等 CSS 宽度过渡（.22s）真正落定到期望值，避免过渡中途读数/读手柄位置造成 flake
    const settleW = (expected, timeout = 3000) => page.waitForFunction((exp) => {
      const el = document.querySelector('.mdv-drawer')
      return el && Math.abs(Math.round(el.getBoundingClientRect().width) - exp) <= 1
    }, expected, { timeout })
    const wNarrow = await drawerW()
    await page.locator('.mdv-head button:has-text("⇔")').click()
    await settleW(Math.min(940, half))
    const wWide = await drawerW()
    assert(wWide > wNarrow + 100, `[${theme}]「⇔ 宽」未生效（${wNarrow} → ${wWide}）`)
    assert(wWide <= half, `[${theme}] 预设宽超过半屏上限（${wWide} > ${half}）`)
    assert(sameLayout(await layoutSnapshot(page), before), `[${theme}] 加宽侧边栏后页面布局变化`)
    log(`✓ [${theme}] 宽/窄切换生效（${wNarrow}px → ${wWide}px）`)

    // T6b 拖拽调宽（2026-09-28 用户要求：可拖拽，最大不超过全局半屏）
    // 几何事实：手柄贴抽屉左缘 → 不触钳制时 抽屉宽 = 视口宽 - 指针x。
    const dragTo = async (targetX) => {
      const h = await page.locator('.mdv-resize').boundingBox()
      assert(h, `[${theme}] 找不到拖拽手柄 .mdv-resize`)
      const y = h.y + Math.min(h.height / 2, 300)
      await page.mouse.move(h.x + h.width / 2, y)
      await page.mouse.down()
      await page.mouse.move(targetX, y, { steps: 8 })
      await page.mouse.up()
      await page.waitForTimeout(150)
    }
    const wAfterDrag = await (async () => {   // 拖到 70vw → 期望 30vw（未触任何钳制）
      await dragTo(VW * 0.7)
      return drawerW()
    })()
    assert(Math.abs(wAfterDrag - (VW - VW * 0.7)) <= 4,
      `[${theme}] 拖拽未按指针跟手（期望 ${VW - VW * 0.7}，实为 ${wAfterDrag}）`)
    assert(wAfterDrag <= Math.floor(VW / 2), `[${theme}] 拖拽后超过半屏上限（${wAfterDrag}）`)

    await dragTo(2)                            // 拖到最左 → 钳到半屏上限
    const wMax = await drawerW()
    assert(Math.abs(wMax - half) <= 2, `[${theme}] 拖到最左应钳到半屏 ${half}，实为 ${wMax}`)
    assert(wMax <= half, `[${theme}] 半屏上限被突破（${wMax} > ${half}）`)

    await dragTo(VW - 10)                      // 拖到最右 → 钳到下限 320
    const wMin = await drawerW()
    assert(Math.abs(wMin - 320) <= 2, `[${theme}] 拖到最右应钳到下限 320，实为 ${wMin}`)

    const lsW = await page.evaluate(() => localStorage.getItem('mdv_drawer_width'))
    assert(Number(lsW) === Math.round(wMin), `[${theme}] 拖拽宽度未持久化（localStorage=${lsW}）`)

    await dragTo(VW * 0.7)                     // 留回可读宽度
    assert(sameLayout(await layoutSnapshot(page), before), `[${theme}] 拖拽调宽后页面布局变化`)
    log(`✓ [${theme}] 拖拽调宽跟手（30vw=${wAfterDrag}px）、半屏上限 ${wMax}px、下限 ${wMin}px、已持久化`)

    // T7 三种关闭方式
    await page.keyboard.press('Escape')
    await page.waitForSelector('.mdv-drawer', { state: 'detached', timeout: 5000 })
    assert(sameLayout(await layoutSnapshot(page), before), `[${theme}] Esc 关闭后布局与初始不一致`)
    log(`✓ [${theme}] Esc 关闭`)

    await openDrawer()
    await page.mouse.click(120, 450)
    await page.waitForSelector('.mdv-drawer', { state: 'detached', timeout: 5000 })
    log(`✓ [${theme}] 点遮罩关闭`)

    await openDrawer()
    await page.locator('.mdv-head button:has-text("✕")').click()
    await page.waitForSelector('.mdv-drawer', { state: 'detached', timeout: 5000 })
    assert(sameLayout(await layoutSnapshot(page), before), `[${theme}] ✕ 关闭后布局与初始不一致`)
    log(`✓ [${theme}] ✕ 关闭`)

    // T8 干净退出
    assert(netBad.length === 0, `[${theme}] 存在失败请求: ` + netBad.join(' | '))
    assert(errors.length === 0, `[${theme}] 页面 JS 错误: ` + errors.join(' | '))
    log(`✓ [${theme}] 无失败请求、无页面 JS 错误`)

    // 打开态截图（人读证据，每主题一张）
    await openDrawer()
    await page.waitForTimeout(600)
    await page.screenshot({ path: `_verify_out/workbench_md_viewer_${theme}.png` })
    await ctx.close()
  }
  log('ALL PASS (dark + light)')
  process.exit(0)
} catch (e) {
  console.error('VERIFY_FAIL:', e.message)
  process.exit(1)
} finally {
  await browser.close()
}

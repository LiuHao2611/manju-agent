// 前端 E2E 验证：/qq-bridge 统一服务面板（Docker 引擎 / NapCat 容器 / bridge / aria2）
// 约定同其它 tests/verify_*.mjs：独立 .mjs，直接 `node` 运行。
//
// 验证内容：
//   1) 4 个服务卡（.svc-card），id 齐全：docker / napcat / bridge / aria2
//   2) 每卡 3 个按钮（启动/重启/停止）+ 状态徽标（在线/离线/未知）
//   3) 每卡的图标件齐备：.svc-orb + 2 个轨道环 .orb-ring + 线稿 SVG .svc-glyph
//   4) 图标是动效：把卡片依次切成 online/wait/offline/unknown，轨道环 animation-name 必须始终非 none
//   5) 状态不重复：.qq-status 全页只有 1 个；「全部启动/重启/停止」各只有 1 个且都在 .qq-svchead 里
//   6) 旧重复件已清除：.qq-sub / .qq-svc / .dash-card 计数均为 0
//   7) 密码回退卡片：.qq-pwd + input[type=password] + 保存/清除/重建 三个按钮
//   8) 卡片吃的是后端真实状态（detail 不含「状态未知」）
//   9) 无前端 pageerror
//  10) 截图存 _shot_qq_services.png 供人工核对
//
// 用法：
//   PLAYWRIGHT_BROWSERS_PATH=D:/AI/.pw-browsers node tests/verify_qq_services.mjs
import { chromium } from 'playwright'

process.env.PLAYWRIGHT_BROWSERS_PATH ||= 'D:/AI/.pw-browsers'
const BASE = process.env.E2E_BASE || 'http://localhost:8099'
const VIEWPORT = { width: 1600, height: 900 }
const SHOT = process.env.SHOT_PATH || '_shot_qq_services.png'

const checks = []
const check = (ok, name, extra = '') => {
  checks.push({ ok, name, extra })
  console.log((ok ? 'PASS ' : 'FAIL ') + name + (extra ? ' | ' + extra : ''))
}

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: VIEWPORT })
const page = await ctx.newPage()
const pageErrors = []
page.on('pageerror', (e) => pageErrors.push(String(e).slice(0, 200)))

await page.goto(BASE + '/qq-bridge', { waitUntil: 'domcontentloaded', timeout: 60000 })

// 切到「机器人配置」页签，服务面板只在这个 tab 下渲染
const cfgTab = page.locator('button:has-text("机器人配置")').first()
if (await cfgTab.count()) {
  await cfgTab.click().catch(() => {})
}
await page.waitForSelector('.svc-card', { timeout: 45000 }).catch(() => {})

const cards = page.locator('.svc-card')
const n = await cards.count()
check(n === 4, '4 个服务卡', '实际=' + n)

const names = []
for (let i = 0; i < n; i++) {
  const t = (await cards.nth(i).innerText()).replace(/\s+/g, ' ').trim()
  names.push(t)
}
const joined = names.join(' || ')
for (const key of ['Docker 引擎', 'NapCat 容器', 'Bridge 服务', 'aria2 下载']) {
  check(joined.includes(key), '卡片存在: ' + key, joined.slice(0, 160))
}

// 每张卡的按钮：启动 / 重启 / 停止
const btnCounts = []
for (let i = 0; i < n; i++) {
  const b = cards.nth(i).locator('.svc-mini')
  btnCounts.push(await b.count())
}
check(btnCounts.every((c) => c === 3), '每卡 3 个按钮(启动/重启/停止)', '实际=' + btnCounts.join(','))

// 每张卡的图标件：轨道环 ×2 + 线稿 SVG
const orbFacts = await page.evaluate(() =>
  [...document.querySelectorAll('.svc-card')].map((c) => ({
    rings: c.querySelectorAll('.svc-orb .orb-ring').length,
    glyph: !!c.querySelector('.svc-orb svg.svc-glyph'),
    glyphPaths: c.querySelectorAll(
      '.svc-orb svg.svc-glyph path, .svc-orb svg.svc-glyph circle, .svc-orb svg.svc-glyph ellipse, .svc-orb svg.svc-glyph rect',
    ).length,
  })),
)
check(
  orbFacts.length === 4 && orbFacts.every((o) => o.rings === 2 && o.glyph && o.glyphPaths >= 3),
  '每卡图标 = 双轨道环 + 线稿 SVG',
  JSON.stringify(orbFacts),
)

const pills = await page.locator('.svc-card .svc-pill').allInnerTexts()
check(
  pills.length === 4 && pills.every((p) => /在线|离线|未知/.test(p)),
  '状态徽标齐全（在线/离线/未知）',
  pills.join('/'),
)

// 三态动效：把卡片依次切成各状态，轨道环 animation 必须一直在动
const anims = await page.evaluate(() => {
  const card = document.querySelector('.svc-card')
  const out = {}
  if (!card) return out
  const orig = card.className
  const ring = () => card.querySelector('.orb-ring')
  for (const st of ['is-online', 'is-wait', 'is-offline', 'is-unknown']) {
    card.className = 'svc-card ' + st
    const cs = getComputedStyle(ring())
    out[st] = cs.animationName + ' / ' + cs.animationDuration
  }
  card.className = orig
  return out
})
check(
  Object.keys(anims).length === 4 && Object.values(anims).every((v) => v && v.split(' / ')[0] !== 'none'),
  '四态轨道环均在动效运行',
  JSON.stringify(anims),
)

// 顶部状态指示灯：唯一，且是四态之一
const stCount = await page.locator('.qq-status').count()
const stClass = stCount ? await page.locator('.qq-status').first().getAttribute('class') : ''
check(stCount === 1, '顶部状态指示灯唯一', 'count=' + stCount)
check(/is-(online|wait|offline|unknown)/.test(stClass || ''), '状态灯带四态之一', stClass || '(空)')
const stAnim = await page.evaluate(() => {
  const r = document.querySelector('.qq-status .st-ring')
  const c = document.querySelector('.qq-status .st-core')
  if (!r) return ''
  const a = getComputedStyle(r)
  const b = c ? getComputedStyle(c) : null
  return `ring=${a.animationName}/${a.animationDuration} core=${b ? b.animationName : '-'}`
})
check(/ring=(?!none)/.test(stAnim), '顶部状态灯轨道环在动', stAnim)

// 「全部启动/重启/停止」各只有 1 个，且都在 .qq-svchead 内
for (const label of ['全部启动', '全部重启', '全部停止']) {
  const inHead = await page.locator(`.qq-svchead button:has-text("${label}")`).count()
  const all = await page.locator(`button:has-text("${label}")`).count()
  check(inHead === 1 && all === 1, '唯一按钮: ' + label, `svchead=${inHead} 全页=${all}`)
}

// 旧的重复件 / 旧 dashboard 必须已删除
const legacy = await page.evaluate(() => ({
  qqSub: document.querySelectorAll('.qq-sub').length,
  qqSvc: document.querySelectorAll('.qq-svc').length,
  dashCard: document.querySelectorAll('.dash-card').length,
}))
check(
  legacy.qqSub === 0 && legacy.qqSvc === 0 && legacy.dashCard === 0,
  '旧重复状态件已删除',
  JSON.stringify(legacy),
)

// 快速登录密码回退卡片
const pwd = await page.evaluate(() => {
  const box = document.querySelector('.qq-pwd')
  if (!box) return null
  return {
    input: box.querySelectorAll('input.qq-pwd-input[type=password]').length,
    btns: [...box.querySelectorAll('button')].map((b) => b.textContent.trim()),
    state: (box.querySelector('.qq-pwd-state') || {}).textContent?.trim() || '',
  }
})
check(!!pwd && pwd.input === 1, '密码输入栏存在（type=password）', JSON.stringify(pwd))
check(
  !!pwd && ['保存', '清除'].every((k) => pwd.btns.some((b) => b.includes(k))) && pwd.btns.some((b) => b.includes('重建')),
  '密码卡片按钮齐全（保存/清除/重建）',
  pwd ? pwd.btns.join(',') : '(无)',
)

// 卡片吃的是后端真实状态（不是前端写死的兜底）
const detailText = await page.locator('.svc-card .svc-detail').allInnerTexts()
check(detailText.every((d) => !d.includes('状态未知')), '服务卡接后端真实状态', detailText.join(' | ').slice(0, 200))

// 4 列网格（宽屏一行四个，不再挤成两行）
const cols = await page.evaluate(() => {
  const el = document.querySelector('.qq-dash')
  return el ? getComputedStyle(el).gridTemplateColumns.split(' ').length : 0
})
check(cols === 4, '服务卡 4 列布局', 'cols=' + cols)

// 顶部区域紧凑 & 不裁切（2026-10-28 瘦身：单行编排头 / 单行密码行 / 搜索下移）
const layout = await page.evaluate(() => {
  const q = (s) => document.querySelector(s)
  const box = (el) => (el ? el.getBoundingClientRect() : null)
  const head = q('.qq-svchead')
  const pwd = q('.qq-pwd')
  const stopBtn = [...document.querySelectorAll('.qq-svchead-r button')].pop()
  const main = q('.qq-main')
  const toolbar = q('.qq-toolbar')
  return {
    headOverflow: head ? head.scrollWidth - head.clientWidth : -1,
    pwdOverflow: pwd ? pwd.scrollWidth - pwd.clientWidth : -1,
    stopRight: stopBtn ? Math.round(box(stopBtn).right) : 0,
    mainRight: main ? Math.round(box(main).right) : 0,
    pwdH: pwd ? Math.round(box(pwd).height) : 0,
    toolbarTop: toolbar ? Math.round(box(toolbar).top) : 0,
    pwdBottom: pwd ? Math.round(box(pwd).bottom) : 0,
    topBlockH: toolbar && main ? Math.round(box(toolbar).top - box(main).top) : 0,
  }
})
check(
  layout.headOverflow <= 0 && layout.pwdOverflow <= 0 && layout.stopRight <= layout.mainRight + 1,
  '顶部区域无横向溢出/按钮不裁切',
  JSON.stringify(layout),
)
check(layout.pwdH > 0 && layout.pwdH < 64, '密码行压成单行', 'height=' + layout.pwdH)
check(layout.toolbarTop > layout.pwdBottom, '搜索栏移到服务区下方', `${layout.toolbarTop} > ${layout.pwdBottom}`)
check(layout.topBlockH < 300, '顶部块高度受控（<300px）', 'topBlockH=' + layout.topBlockH)

// ---- 服务实时日志弹窗（每卡一个纯图标按钮） ----
const logBtnCount = await page.locator('.svc-card .svc-logbtn').count()
check(logBtnCount === 4, '每卡 1 个纯图标日志按钮', 'count=' + logBtnCount)
const logBtnText = (await page.locator('.svc-card .svc-logbtn').first().innerText()).trim()
check(logBtnText === '', '日志按钮无文字（纯图标）', JSON.stringify(logBtnText))

const LOG_CARDS = ['Docker 引擎', 'NapCat 容器', 'Bridge 服务', 'aria2 下载']
// 逐个服务打开弹窗：标题对得上、有日志行
for (let i = 0; i < LOG_CARDS.length; i++) {
  await page.locator('.svc-card .svc-logbtn').nth(i).click()
  await page.waitForSelector('.qq-logmodal', { timeout: 20000 })
  await page.waitForSelector('.qq-logmodal .log-line', { timeout: 20000 }).catch(() => {})
  const title = (await page.locator('.qq-loghead .log-title').innerText()).trim()
  const lines = await page.locator('.qq-logmodal .log-line').count()
  const hint = (await page.locator('.qq-loghead .log-live').innerText()).trim()
  check(
    title.includes(LOG_CARDS[i]) && lines > 0,
    `日志弹窗可开: ${LOG_CARDS[i]}`,
    `title=${title} lines=${lines} live=${hint}`,
  )
  await page.locator('.log-x').click()
  await page.waitForSelector('.qq-logmodal', { state: 'detached', timeout: 8000 }).catch(() => {})
}

// bridge 日志：自动跟随底部 + 打开期间 2s 轮询（实时）
let logReqs = 0
const onReq = (r) => {
  if (r.url().includes('/qq-bridge/service/log')) logReqs++
}
page.on('request', onReq)
await page.locator('.svc-card .svc-logbtn').nth(2).click()
await page.waitForSelector('.qq-logmodal .log-line', { timeout: 20000 })
await page.waitForTimeout(1200)
const follow = await page.evaluate(() => {
  const el = document.querySelector('.qq-logmodal .log-body')
  return { top: Math.round(el.scrollTop), max: Math.round(el.scrollHeight - el.clientHeight) }
})
check(follow.max > 0 && follow.top >= follow.max - 30, '打开即自动滚到最新行', JSON.stringify(follow))

const reqBefore = logReqs
await page.waitForTimeout(5200)
check(logReqs - reqBefore >= 2, '打开期间每 2s 轮询（实时）', `新增请求=${logReqs - reqBefore}`)

const chips = await page.locator('.qq-logmodal .log-sub').innerText()
check(/每 2s 刷新/.test(chips) && /末 \d+ 行/.test(chips), '弹窗标注刷新节奏与行数', chips.replace(/\s+/g, ' ').slice(0, 120))

// Esc 关闭
await page.keyboard.press('Escape')
const closedByEsc = (await page.locator('.qq-logmodal').count()) === 0
check(closedByEsc, 'Esc 可关闭弹窗')

// 点遮罩关闭
await page.locator('.svc-card .svc-logbtn').nth(1).click()
await page.waitForSelector('.qq-logmodal', { timeout: 20000 })
await page.locator('.qq-logmask').click({ position: { x: 6, y: 6 } })
await page.waitForTimeout(300)
check((await page.locator('.qq-logmodal').count()) === 0, '点遮罩可关闭弹窗')
page.off('request', onReq)

check(pageErrors.length === 0, '无前端 pageerror（含弹窗操作）', pageErrors.join(' ; ').slice(0, 200))

await page.screenshot({ path: SHOT, fullPage: false })
console.log('screenshot -> ' + SHOT)

await browser.close()

const failed = checks.filter((c) => !c.ok)
console.log(`\n${checks.length - failed.length}/${checks.length} passed`)
process.exit(failed.length ? 1 : 0)

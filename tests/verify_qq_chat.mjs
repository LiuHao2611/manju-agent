// 前端 E2E 验证：对话页（2026-10-28 全量重构 · 桌面 QQ 三段式）
// 约定同其它 tests/verify_*.mjs：独立 .mjs，直接 `node` 运行。
//
// 覆盖：
//   布局  三栏结构 / 侧栏宽度 / 输入区存在 / 图标快捷条 / 会话列表三要素
//   展示  自己消息右对齐且紫色气泡 / 对方左对齐 / 时间在 meta 行 / 无横向溢出
//   交互  Enter 发送（真拦截请求校验 body）/ Shift+Enter 换行 / @ 成员面板 / 表情面板
//         引用回复（请求带 CQ:reply）/ 消息右键菜单 / Ctrl+F 搜索命中 / Esc 关闭
//         成员 hover 动作 / 群资料面板 / Alt+↓ 切会话 / 窄屏自动收起右栏
//
// 说明：发送请求用 page.route 拦截后回 {ok:true}，**不往真实 QQ 群发消息**，避免污染群聊。
//
// 用法：PLAYWRIGHT_BROWSERS_PATH=D:/AI/.pw-browsers node tests/verify_qq_chat.mjs
import { chromium } from 'playwright'

process.env.PLAYWRIGHT_BROWSERS_PATH ||= 'D:/AI/.pw-browsers'
const BASE = process.env.E2E_BASE || 'http://localhost:8099'
const GROUP_NAME = process.env.E2E_GROUP_NAME || '请填写群聊名称'
const SHOT = process.env.SHOT_PATH || '_shot_qq_chat_verify.png'

const checks = []
const check = (ok, name, extra = '') => {
  checks.push({ ok, name, extra })
  console.log((ok ? 'PASS ' : 'FAIL ') + name + (extra ? ' | ' + extra : ''))
}
const box = async (page, sel) => page.evaluate((s) => {
  const e = document.querySelector(s)
  if (!e) return null
  const r = e.getBoundingClientRect()
  return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) }
}, sel)

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 2 })
const page = await ctx.newPage()
const pageErrors = []
page.on('pageerror', (e) => pageErrors.push(String(e).slice(0, 200)))

// 拦发送请求：记录 body，回 ok，绝不打到真实 QQ
const sent = []
await page.route('**/api/qq/send_msg', async (route) => {
  try { sent.push(JSON.parse(route.request().postData() || '{}')) } catch (e) { sent.push({ parse_error: String(e) }) }
  await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, message_id: 900001 }) })
})

// 回源同步请求计数（打开会话 / 手动刷新都应触发 /api/qq/history/sync）
const syncCalls = []
page.on('request', (r) => { if (r.url().includes('/api/qq/history/sync')) syncCalls.push(r.url()) })

await page.goto(BASE + '/qq-bridge', { waitUntil: 'domcontentloaded', timeout: 60000 })
const chatTab = page.locator('button:has-text("对话")').first()
if (await chatTab.count()) await chatTab.click().catch(() => {})
await page.waitForSelector('.qqc', { timeout: 30000 })
await page.waitForSelector('.cv', { timeout: 45000 })
await page.waitForTimeout(6000)   // 首屏要拉会话 + 群 + 成员，跨端口请求慢

/* ---------------------------------------------------------------- 布局 */
const side = await box(page, '.side')
const main = await box(page, '.qc-main')
const info = await box(page, '.info')
check(!!side && !!main && !!info, '三栏齐备：会话列表 / 消息区 / 信息栏', JSON.stringify({ side: side?.w, main: main?.w, info: info?.w }))
check(side && side.w >= 240 && side.w <= 320, '侧栏宽度 240~320', 'w=' + side?.w)
check(main && main.w >= 600, '中栏宽度 ≥600', 'w=' + main?.w)

const composer = await box(page, '.composer')
const ta = page.locator('.comp-input')
check(!!composer && (await ta.count()) === 1, '输入区存在（桌面 QQ 必备）', 'h=' + (composer?.h || 0))
check(await ta.isEnabled(), '输入框可用')
check((await page.locator('.send-btn').count()) === 1, '发送按钮存在')

const icount = await page.locator('.head-r .ibtn').count()
check(icount >= 4, '顶部快捷操作图标条 ≥4', '实际=' + icount)

check(syncCalls.length >= 1, '打开会话会回源 NapCat 补齐历史', 'sync=' + syncCalls.length + ' ' + (syncCalls[0] || '').split('?')[1])

const cvCount = await page.locator('.cv').count()
check(cvCount >= 3, '会话列表 ≥3 条', '实际=' + cvCount)
check((await page.locator('.cv-time').count()) >= cvCount, '每条会话都有时间')
check((await page.locator('.cv-last').count()) >= cvCount, '每条会话都有最后消息摘要')

/* ---------------------------------------------------------------- 消息流 */
const rows = await page.locator('.row').count()
const outRows = await page.locator('.row.out').count()
check(rows > 0, '消息已渲染', 'rows=' + rows)
check(outRows > 0, '存在「自己发的」消息（右侧）', 'out=' + outRows)
check((await page.locator('.row.out .bubble').count()) > 0, '自己消息使用气泡样式')

// 右对齐：out 气泡右边缘应在中栏右侧 60% 之后；in 气泡左边缘在 40% 之前
const align = await page.evaluate(() => {
  const m = document.querySelector('.qc-main').getBoundingClientRect()
  const outs = [...document.querySelectorAll('.row.out .bubble')]
  const ins = [...document.querySelectorAll('.row:not(.out) .bubble')]
  const right = outs.map((e) => e.getBoundingClientRect().right)
  const left = ins.map((e) => e.getBoundingClientRect().left)
  return {
    mid: Math.round(m.x + m.width / 2),
    outMaxRight: right.length ? Math.round(Math.max(...right)) : null,
    inMinLeft: left.length ? Math.round(Math.min(...left)) : null,
    mainRight: Math.round(m.right),
  }
})
check(align.outMaxRight !== null && align.outMaxRight > align.mid, '自己消息靠右（气泡右边缘越过中线）', JSON.stringify(align))
check(align.inMinLeft !== null && align.inMinLeft < align.mid, '对方消息靠左（气泡左边缘在中线左侧）', JSON.stringify(align))

const overflow = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }))
check(overflow.sw <= overflow.iw + 1, '页面无横向溢出', JSON.stringify(overflow))

const tailHint = await page.locator('.comp-bar').innerText()
check(/Enter/.test(tailHint) && /Shift/.test(tailHint), '输入区有键位提示', tailHint.replace(/\s+/g, ' ').slice(0, 60))

/* ---------------------------------------------------------------- 切到群聊 */
const groupItem = page.locator('.cv', { hasText: GROUP_NAME }).first()
if (await groupItem.count()) await groupItem.click()
await page.waitForTimeout(2500)
const headText = await page.locator('.main-head').innerText()
check(/群号/.test(headText), '群聊头像信息显示群号', headText.replace(/\s+/g, ' ').slice(0, 80))

const syncAfterGroup = syncCalls.filter((u) => u.includes('scene=group')).length
check(syncAfterGroup >= 1, '群聊打开时按 scene=group 回源', 'group sync=' + syncAfterGroup)

// 手动刷新：应先回源、再读库，并给出 toast 反馈
const syncBeforeRefresh = syncCalls.length
await page.locator('.head-r .ibtn[title="刷新当前会话"]').click()
await page.waitForTimeout(2500)
check(syncCalls.length > syncBeforeRefresh, '手动刷新会触发回源', `${syncBeforeRefresh} → ${syncCalls.length}`)

const memberRows = await page.locator('.mlist .mrow').count()
check(memberRows > 0, '右侧群成员列表已加载', 'members=' + memberRows)
check((await page.locator('.info-quick .qbtn').count()) >= 2, '群资料快捷操作 ≥2（全员禁言 / 黑名单）')

/* ---------------------------------------------------------------- 发送：Enter */
await ta.click()
await page.keyboard.type('E2E 键盘发送测试')
await page.waitForTimeout(200)
check((await page.locator('.send-btn').isEnabled()), '有内容时发送按钮可用')
const cnt = await page.locator('.count').innerText()
check(/\d+\s*\/\s*2000/.test(cnt), '字数统计显示 x / 2000', cnt)

await page.keyboard.press('Enter')
await page.waitForTimeout(1200)
check(sent.length === 1, 'Enter 触发一次发送', 'sent=' + sent.length)
check(sent[0] && sent[0].scene === 'group' && Number(sent[0].group_id) > 0 && /E2E 键盘发送测试/.test(sent[0].message || ''),
  '请求体含 scene=group / group_id / message', JSON.stringify(sent[0] || {}).slice(0, 160))
check((await ta.inputValue()) === '', '发送后输入框已清空')
check(await page.locator('.send-btn').isDisabled(), '空输入时发送按钮禁用')

/* ---------------------------------------------------------------- Shift+Enter 换行 */
await ta.click()
await page.keyboard.type('第一行')
await page.keyboard.down('Shift')
await page.keyboard.press('Enter')
await page.keyboard.up('Shift')
await page.keyboard.type('第二行')
await page.waitForTimeout(200)
const multi = await ta.inputValue()
check(multi.includes('\n') && sent.length === 1, 'Shift+Enter 换行而不发送', JSON.stringify(multi))

/* ---------------------------------------------------------------- 表情面板 */
await page.locator('.comp-bar .tbtn').first().click()
await page.waitForTimeout(300)
check((await page.locator('.pop-emoji').count()) === 1, '表情面板可打开')
const beforeEmoji = await ta.inputValue()
await page.locator('.pop-emoji .em').first().click()
await page.waitForTimeout(200)
const afterEmoji = await ta.inputValue()
check(afterEmoji.length > beforeEmoji.length && afterEmoji !== beforeEmoji, '点击表情插入到输入框', JSON.stringify(afterEmoji.slice(-6)))

/* ---------------------------------------------------------------- @ 成员 */
await ta.fill('')
const atBtn = page.locator('.comp-bar .tbtn').nth(1)
await atBtn.click()
await page.waitForTimeout(400)
check((await page.locator('.pop-at').count()) === 1, '@ 成员面板可打开')
const atItems = await page.locator('.pop-at .at-item').count()
check(atItems > 0, '@ 面板有成员可选', 'items=' + atItems)
await page.locator('.pop-at .at-item').first().click()
await page.waitForTimeout(300)
const atVal = await ta.inputValue()
check(/\[CQ:at,qq=\d+\]/.test(atVal), '@ 插入 CQ:at 码', JSON.stringify(atVal))

/* ---------------------------------------------------------------- 引用回复 */
await ta.fill('')
await page.locator('.row .bubble').last().hover()
await page.waitForTimeout(250)
const actsVisible = await page.evaluate(() => {
  const r = document.querySelector('.row:hover .r-acts') || document.querySelector('.r-acts')
  return r ? getComputedStyle(r).opacity : null
})
check(actsVisible === '1', 'hover 消息出现快捷动作条', 'opacity=' + actsVisible)
await page.locator('.row .r-acts').last().locator('button').nth(1).click()
await page.waitForTimeout(300)
check((await page.locator('.quote').count()) === 1, '引用条出现')
const quoteText = await page.locator('.quote').innerText()
check(/回复/.test(quoteText), '引用条显示被引用人', quoteText.replace(/\s+/g, ' ').slice(0, 40))

await ta.click()
await page.keyboard.type('引用测试')
await page.keyboard.press('Enter')
await page.waitForTimeout(900)
const last = sent[sent.length - 1] || {}
check(sent.length === 2 && /^\[CQ:reply,id=\d+\]/.test(last.message || ''),
  '引用发送时带上 CQ:reply', JSON.stringify(last.message || '').slice(0, 60))
check((await page.locator('.quote').count()) === 0, '发送后引用条消失')

/* ---------------------------------------------------------------- 右键菜单 */
await page.locator('.row .bubble').last().click({ button: 'right' })
await page.waitForTimeout(300)
check((await page.locator('.ctx').count()) === 1, '消息右键菜单可打开')
const ctxText = await page.locator('.ctx').innerText()
check(/引用回复/.test(ctxText) && /撤回/.test(ctxText), '菜单含引用 / 撤回', ctxText.replace(/\s+/g, ' ').slice(0, 60))
await page.keyboard.press('Escape')
await page.waitForTimeout(250)
check((await page.locator('.ctx').count()) === 0, 'Esc 关闭右键菜单')

/* ---------------------------------------------------------------- 搜索 */
await page.keyboard.press('Control+f')
await page.waitForTimeout(400)
check((await page.locator('.main-search').count()) === 1, 'Ctrl+F 打开会话内搜索')
await page.locator('.main-search input').fill('的')
await page.waitForTimeout(500)
const hitN = await page.locator('.hit-n').innerText()
const hitRows = await page.locator('.row.hit').count()
check(hitRows > 0, '搜索命中并高亮消息', 'hits=' + hitRows + ' / ' + hitN)
await page.keyboard.press('Escape')
await page.waitForTimeout(250)
check((await page.locator('.main-search').count()) === 0, 'Esc 关闭搜索')

/* ---------------------------------------------------------------- 成员 hover 动作 */
await page.locator('.mlist .mrow').first().hover()
await page.waitForTimeout(250)
const macts = await page.evaluate(() => {
  const e = document.querySelector('.mlist .mrow:hover .m-acts')
  return e ? getComputedStyle(e).opacity : null
})
check(macts === '1', '成员 hover 出现快捷动作', 'opacity=' + macts)

/* ---------------------------------------------------------------- 草稿按会话隔离 */
await ta.click()
await ta.fill('草稿只在当前会话')
const groupKeyName = (await page.locator('.head-name').innerText()).trim()
await page.locator('.cv', { hasText: 'QQ 10001' }).first().click()
await page.waitForTimeout(1600)
check((await ta.inputValue()) === '', '切到别的会话，输入框不串草稿', JSON.stringify(await ta.inputValue()))
await page.locator('.cv', { hasText: groupKeyName }).first().click()
await page.waitForTimeout(1600)
check((await ta.inputValue()) === '草稿只在当前会话', '切回原会话，草稿还在', JSON.stringify(await ta.inputValue()))
await ta.fill('')

/* ---------------------------------------------------------------- Alt+↓ 切会话 */
const beforeName = await page.locator('.head-name').innerText()
await page.locator('.comp-input').click()
await page.keyboard.down('Alt')
await page.keyboard.press('ArrowDown')
await page.keyboard.up('Alt')
await page.waitForTimeout(1800)
const afterName = await page.locator('.head-name').innerText()
check(afterName !== beforeName, 'Alt+↓ 切换会话', beforeName + ' → ' + afterName)

/* ---------------------------------------------------------------- 无前端异常 */
check(pageErrors.length === 0, '无前端 pageerror', pageErrors.join(' | ').slice(0, 200))

await page.locator('.cv', { hasText: GROUP_NAME }).first().click().catch(() => {})
await page.waitForTimeout(1200)
await page.screenshot({ path: SHOT })

/* ---------------------------------------------------------------- 窄屏收起右栏 */
await page.setViewportSize({ width: 1280, height: 860 })
await page.waitForTimeout(900)
const infoW = (await box(page, '.info'))?.w
const compactOff = await page.evaluate(() => document.querySelector('.info')?.classList.contains('off'))
check(compactOff === true && infoW === 0, '窄屏（1280）自动收起信息栏', 'w=' + infoW)
const ov2 = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }))
check(ov2.sw <= ov2.iw + 1, '窄屏无横向溢出', JSON.stringify(ov2))
await page.screenshot({ path: SHOT.replace(/\.png$/, '_1280.png') })

const pass = checks.filter((c) => c.ok).length
console.log('\n==============================')
console.log(`PASS ${pass}/${checks.length}`)
if (pass !== checks.length) {
  console.log('FAILED:')
  for (const c of checks.filter((x) => !x.ok)) console.log(' - ' + c.name + ' | ' + c.extra)
}
await browser.close()
process.exit(pass === checks.length ? 0 : 1)

// 验证「创意工坊 / 灵感卡」前端 UI 闭环（任务 1/2/3/4/7）。
//
// 判定方式：真实浏览器操作 + 真实后端 API 双向核对（UI 看到的结果必须能在
// 后端查到，反之亦然），全部走 assert，失败即非零退出。
//
// 设计原则：
//   * 不触发任何需要 ARK key 的调用（看图触发 / 从图到故事只验 UI 可达与
//     参数校验，不真的生图），避免消耗用户额度、也避免无 key 时测试不稳定。
//   * 自造的测试数据在 finally 中按 pid 精确删除，不污染用户真实库。
//   * ignoreHTTPCache 避免浏览器喂旧 bundle（历史踩坑：改完前端跑的还是老 chunk）。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:7788/api/v1'
const errors = []
const createdPids = []   // 我的词库 pid，finally 清理
const createdPending = [] // 待审 pending_id

function assert(cond, msg) {
  if (!cond) throw new Error('ASSERT FAIL: ' + msg)
}
const log = (s) => console.log(s)

async function api(path, body, method = 'POST') {
  const opt = { method, headers: { 'Content-Type': 'application/json' } }
  if (body) opt.body = JSON.stringify(body)
  const r = await fetch(API + path, opt)
  const j = await r.json().catch(() => ({}))
  return { status: r.status, body: j }
}

let browser, page
try {
  // ---------- 0) 预置数据：造 1 条待审词条，保证审核中心有东西可点 ----------
  const zhPending = 'E2E待审词_' + Date.now()
  const rSub = await api('/creative/lex/submit', {
    zh: zhPending, en: 'e2e pending word', group_name: 'E2E分组', source: 'reverse_image',
  })
  assert(rSub.status === 200, '预置待审词条失败：' + JSON.stringify(rSub.body))
  createdPending.push(rSub.body.data.pending_id)
  log('预置待审词条 =', zhPending)

  // ---------- 1) 打开页面 ----------
  browser = await chromium.launch()
  const ctx = await browser.newContext({ ignoreHTTPCache: true, viewport: { width: 1440, height: 900 } })
  page = await ctx.newPage()
  const pageErrors = []
  page.on('pageerror', (e) => pageErrors.push(String(e)))
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  await page.waitForTimeout(1200)

  // ---------- 2) 任务 3：从图到故事 tab 可达（2026-09-10 迁入 tab，不再是 dialog）----------
  const storyTab = page.locator('.tab', { hasText: '从图到故事' }).first()
  assert(await storyTab.count() > 0, '未找到「从图到故事」tab（任务3 入口缺失）')
  await storyTab.click()
  await page.waitForTimeout(600)
  const storyPaneVisible = await page.locator('.story-pane').isVisible().catch(() => false)
  assert(storyPaneVisible, '点击后「从图到故事」tab 内容未出现')
  log('✓ 任务3 从图到故事：tab 可达')
  // 切回工作台（无需关闭弹窗，只是换 tab）
  await page.locator('.tab', { hasText: '创作工作台' }).first().click()
  await page.waitForTimeout(300)

  // ---------- 3) 任务 2：看图触发模式可切换 ----------
  // 注意：「看图触发」在 activeTab==='inspire' 的容器内（v-show），默认 tab 是
  // browse，必须先切到「灵感卡」否则元素存在但不可见（真实踩坑）。
  const inspireTab = page.locator('.tab:has-text("灵感卡")').first()
  assert(await inspireTab.count() > 0, '未找到「灵感卡」Tab')
  await inspireTab.click()
  await page.waitForTimeout(600)

  const imgMode = page.locator('.mp:has-text("看图触发")').first()
  assert(await imgMode.count() > 0, '未找到「看图触发」模式切换（任务2 入口缺失）')
  await imgMode.click()
  await page.waitForTimeout(400)
  const modeOn = await page.locator('.mp.on:has-text("看图触发")').count()
  assert(modeOn > 0, '点击后「看图触发」未进入激活态（.mp.on 未出现）')
  log('✓ 任务2 看图触发：模式切换生效')

  // ---------- 4) 任务 4：审核中心 —— 红点 + 待审列表 + 仅入我的词库 ----------
  const reviewTab = page.locator('.tab:has-text("审核中心")').first()
  assert(await reviewTab.count() > 0, '未找到「审核中心」Tab（任务4 缺失）')
  await reviewTab.click()
  await page.waitForTimeout(900)

  // 红点必须显示，且计数与后端一致
  const dot = page.locator('.tab:has-text("审核中心") .dot-red').first()
  const dotVisible = await dot.isVisible().catch(() => false)
  assert(dotVisible, '有待审词条但审核中心红点未显示')
  const rCount = await api('/creative/lex/pending_count', null, 'GET')
  const backendCount = rCount.body.data.count
  const dotText = (await dot.textContent() || '').trim()
  assert(Number(dotText) === backendCount,
    '红点计数(%s)与后端 pending_count(%s) 不一致'.replace('%s', dotText).replace('%s', backendCount))
  log('✓ 任务4 红点计数 =', dotText, '（后端一致）')

  // 待审条目出现且含我们造的词
  const pendItem = page.locator('.pending-item:has-text("' + zhPending + '")').first()
  await pendItem.waitFor({ state: 'visible', timeout: 8000 })
  log('✓ 任务4 待审条目已渲染 =', zhPending)

  // 点「仅入我的词库」→ 该条应从待审队列消失
  await pendItem.locator('button:has-text("仅入我的词库")').click()
  await page.waitForTimeout(1200)
  const stillThere = await page.locator('.pending-item:has-text("' + zhPending + '")').count()
  assert(stillThere === 0, '执行「仅入我的词库」后，该条仍留在待审队列')
  log('✓ 任务4 「仅入我的词库」后离开待审队列')

  // 后端核对该条状态确实变成 personal
  const rAfter = await api('/creative/lex/pending?status=personal&limit=100', null, 'GET')
  const hitAfter = (rAfter.body.data.items || []).find((i) => i.zh === zhPending)
  assert(hitAfter, '后端未把该条标记为 personal')
  log('✓ 任务4 后端状态已转 personal')

  // ---------- 5) 任务 7：我的词库 —— 审核动作联动 + 手动添加 + 计数 ----------
  const mylibTab = page.locator('.tab:has-text("我的词库")').first()
  assert(await mylibTab.count() > 0, '未找到「我的词库」Tab（任务7 缺失）')
  await mylibTab.click()
  await page.waitForTimeout(1000)

  // 审核动作联动进来的词条应出现在我的词库
  const libItem = page.locator('.ml-card:has-text("' + zhPending + '")').first()
  await libItem.waitFor({ state: 'visible', timeout: 8000 })
  log('✓ 任务7 审核动作联动：词条已进入我的词库')

  // 手动添加一条
  const zhMine = 'E2E我的词_' + Date.now()
  await page.locator('.ml-form input[placeholder="中文名（必填）"]').fill(zhMine)
  await page.locator('.ml-form input[placeholder="英文提示词"]').fill('my e2e word')
  await page.locator('.ml-form input[placeholder="分组"]').fill('E2E我的分组')
  await page.locator('.ml-form button:has-text("添加")').click()
  await page.waitForTimeout(1200)

  const mineCard = page.locator('.ml-card:has-text("' + zhMine + '")').first()
  await mineCard.waitFor({ state: 'visible', timeout: 8000 })
  log('✓ 任务7 手动添加词条成功 =', zhMine)

  // 头部计数必须与实际渲染一致（防止渲染中断导致数量对不上）
  const headText = await page.locator('.ml-head').first().textContent()
  const m = /(\d+)\s*条/.exec(headText || '')
  const headCount = m ? Number(m[1]) : NaN
  const rendered = await page.locator('.ml-tabs .el-tab-pane:visible .ml-card').count()
  assert(!Number.isNaN(headCount), '我的词库头部计数解析失败：' + headText)
  assert(headCount === rendered,
    '头部计数(%s)与实际渲染卡片数(%s)不一致，可能存在渲染中断'.replace('%s', headCount).replace('%s', rendered))
  log('✓ 任务7 头部计数', headCount, '== 实际渲染', rendered)

  // 记录 pid 以便清理
  const rPer = await api('/creative/lex/personal?limit=500', null, 'GET')
  for (const it of (rPer.body.data.items || [])) {
    if (it.zh === zhMine || it.zh === zhPending) createdPids.push(it.pid)
  }

  // ---------- 6) 任务 6：导演冲突检查（生成前拦截可达性）----------
  // 纯本地规则，不需要 ARK：调用后端确认冲突能被识别（UI 侧由生成按钮触发，
  // 此处至少保证后端规则在线，UI 不因端点 500 而崩）。
  const rChk = await api('/creative/director_check', {
    items: [{ zh: '写实', neg: false }, { zh: '二次元', neg: false }],
  })
  assert(rChk.status === 200, 'director_check 返回非 200：' + rChk.status)
  assert(rChk.body.data.passed === false, '写实+二次元 未判定为冲突')
  log('✓ 任务6 导演冲突检查：识别写实/二次元冲突')

  // ---------- 7) 无 JS 运行时错误 ----------
  assert(pageErrors.length === 0, '页面出现 JS 运行时错误：' + pageErrors.join(' | '))
  log('✓ 无 JS 运行时错误')

  log('\nCREATIVE_EXTRAS_UI_OK')
} catch (e) {
  errors.push(String(e && e.message || e))
  console.error('\n[FAILED]', e && e.message || e)
} finally {
  // 清理自造数据（按精确 id，绝不误删用户数据）
  for (const pid of createdPids) {
    try { await api('/creative/lex/personal_remove', { pid }) } catch (_) {}
  }
  if (createdPids.length) log('\n已清理我的词库测试数据：' + createdPids.length + ' 条')

  // pending 无删除端点：对仍处于 pending 的自造记录执行 reject，
  // 让它离开审核队列，避免测试残留污染用户真实待办列表。
  for (const pendId of createdPending) {
    try { await api('/creative/lex/review', { pending_id: pendId, action: 'reject' }) } catch (_) {}
  }
  if (createdPending.length) log('已驳回（移出待审队列）测试数据：' + createdPending.length + ' 条')
  if (browser) await browser.close()
}

if (errors.length) {
  console.error('\n===== ' + errors.length + ' 项失败 =====')
  process.exit(1)
}
process.exit(0)

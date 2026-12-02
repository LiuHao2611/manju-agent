// 创意工坊·思考流「live 气泡无法折叠/默认展开」验证（2026-09-21 修复回归）
//
// 用户报：思考流里某个气泡默认展开、点折叠无效，永远弹开。
// 根因（已修）：liveRids 是 computed，isLiveRec 读取每条记录的 full_text/reasoning/summary/
//   duration_ms，因此流式 record_update 每推一个 delta（或 3s 轮询重新赋值 current.value.records
//   生成新数组）都会重算 liveRids → watch(liveRids) 每轮都执行 `expanded = 最后一条 live 记录`，
//   把用户刚折叠的 live 气泡又强制展开。
// 修复：新增 manualCollapsedLive 覆盖标记——用户手动折叠某条 live 记录时记下 rid，
//   watch(liveRids) 在 live 集合未变（同一记录继续流式）时不强行重新展开；
//   新记录进入流式（live 集合变化）即解除覆盖，正常自动展开新记录。
//
// 本测试（确定性·不触发模型调用）：
//   造一个「进行中 + 含 1 条 live 记录」的夹具会话 → 打开 →
//   断言 live 气泡默认已展开（自动展开未坏）→ 点折叠 → 断言已折叠 →
//   跨过 ≥1 个 3s 轮询周期（真实重放 watch(liveRids)）→ 断言仍保持折叠（修复点）→
//   再展开/再折叠并跨轮询 → 断言双向 toggle 均持久。
//
// 依赖：tests/fixture_think_live_collapse.py 造出的标题含 "[气泡折叠]" 的会话；7788/8099 在线。
// 若未发现该夹具会话会自动调用 fixture 脚本创建（幂等）。
// 全过打印 THINK_COLLAPSE_LIVE_OK；任一失败打印 THINK_COLLAPSE_LIVE_FAIL 且退出码非 0。
import { chromium } from 'playwright'
import { spawnSync } from 'child_process'
import { fileURLToPath } from 'url'
import { dirname, join } from 'path'

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const BASE = 'http://127.0.0.1:8099'
const FILTER = '[气泡折叠]'
const PY = 'C:/Users/L/.workbuddy/binaries/python/versions/3.13.12/python.exe'
let failed = 0
const fail = (m) => { console.log('FAIL:', m); failed++ }
const ok = (m) => console.log('✓', m)
const step = (m) => console.log('·', m)

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1280, height: 960 } })
const liveState = () => page.evaluate(() => {
  const el = document.querySelector('.think.live')
  if (!el) return { live: false, collapsed: null, hasPreview: false }
  const caret = el.querySelector('.th-caret')
  return {
    live: true,
    collapsed: caret ? caret.classList.contains('collapsed') : null,
    hasPreview: !!el.querySelector('.th-live'),
  }
})

// 在导航前先把夹具造好，保证会话库列表在页面加载时就已经包含它（避免抽屉遮罩干扰重开）
// 必须指向后端实际使用的库 server/_work_snapshot.db（与 MANJU_DB_PATH 一致），否则夹具写进默认库不可见
spawnSync(PY, [join(ROOT, 'tests', 'fixture_think_live_collapse.py')], {
  stdio: 'ignore',
  env: { ...process.env, MANJU_DB_PATH: 'D:/AI/manju_agent/server/_work_snapshot.db' },
})

async function openFixture() {
  await page.locator('.wb-btn', { hasText: '会话库' }).first().click()
  await page.locator('.lib-item').first().waitFor({ state: 'visible', timeout: 15000 })
  let n = await page.locator('.lib-item', { hasText: FILTER }).count()
  if (!n) {
    // 列表可能已在页面加载时定格：刷新一次再试
    await page.reload({ waitUntil: 'domcontentloaded' })
    await page.locator('.wb-center').first().waitFor({ state: 'visible', timeout: 20000 })
    await page.locator('.wb-btn', { hasText: '会话库' }).first().click()
    await page.locator('.lib-item').first().waitFor({ state: 'visible', timeout: 15000 })
    n = await page.locator('.lib-item', { hasText: FILTER }).count()
  }
  if (!n) { fail('会话库中没有标题含 "' + FILTER + '" 的夹具会话，请先运行 fixture_think_live_collapse.py'); throw new Error('no fixture') }
  await page.locator('.lib-item', { hasText: FILTER }).first().click()
  await page.locator('.wb-lib-mask').first().waitFor({ state: 'hidden', timeout: 8000 })
}

try {
  await page.goto(BASE + '/creative', { waitUntil: 'domcontentloaded' })
  await page.locator('.wb-center').first().waitFor({ state: 'visible', timeout: 20000 })

  await openFixture()

  // 等待 live 气泡出现
  await page.locator('.think.live').first().waitFor({ state: 'visible', timeout: 15000 })
  ok('夹具会话已加载，live 气泡存在')

  let s = await liveState()
  step('加载后 live 气泡: ' + JSON.stringify(s))
  if (!s.live) fail('未找到 .think.live（live 气泡）')
  else ok('找到 live 气泡')
  if (!s.hasPreview) fail('live 气泡未渲染流式预览 .th-live（summary/full_text 不符合 live 形态）')
  else ok('live 气泡渲染流式预览 .th-live')

  // 断言①：默认应自动展开（caret 不带 collapsed）
  if (s.collapsed === true) fail('live 气泡默认被折叠（自动展开失效）——预期默认展开')
  else if (s.collapsed === false) ok('live 气泡默认已自动展开（自动展开正常）')
  else fail('无法读取 live 气泡 caret 状态')

  // 点折叠
  await page.locator('.think.live .th-caret').first().scrollIntoViewIfNeeded()
  await page.locator('.think.live .th-caret').first().click()
  await page.waitForTimeout(300)
  s = await liveState()
  step('点折叠后: ' + JSON.stringify(s))
  if (s.collapsed !== true) fail('点折叠无效——live 气泡仍展开（旧 BUG 复现）')
  else ok('点折叠生效，live 气泡已收起')

  // 断言②（核心修复）：跨过 ≥1 个 3s 轮询周期，轮询重放 watch(liveRids) 后应保持折叠
  await page.waitForTimeout(3700)
  s = await liveState()
  step('跨 3s 轮询后: ' + JSON.stringify(s))
  if (s.collapsed !== true) fail('跨轮询后 live 气泡被重新强制展开（旧 BUG 复发：watch(liveRids) 每轮重放）')
  else ok('跨 3s 轮询后 live 气泡仍保持折叠（修复生效）')

  // 断言③：双向 toggle 都持久 —— 再展开 → 应展开；再折叠 → 应折叠且跨轮询保持
  await page.locator('.think.live .th-caret').first().click()
  await page.waitForTimeout(200)
  s = await liveState()
  if (s.collapsed !== false) fail('再次点击未能展开 live 气泡')
  else ok('再次点击可展开 live 气泡')
  await page.locator('.think.live .th-caret').first().click()
  await page.waitForTimeout(200)
  s = await liveState()
  if (s.collapsed !== true) fail('再次点击未能收起 live 气泡')
  else ok('再次点击可收起 live 气泡')
  await page.waitForTimeout(3700)
  s = await liveState()
  if (s.collapsed !== true) fail('二次折叠后跨轮询又被重新展开')
  else ok('二次折叠跨轮询仍保持收起（双向持久）')

  // 断言④（不破坏普通气泡）：普通 .think:not(.live) 应可正常 toggle。
  // 用页内 .click() 触发 Vue 的 @click 处理器（不受粘性顶栏 .wb-top 的指针事件拦截影响），
  // 并在点击后等待一拍再读状态——Vue 的 class 更新在 nextTick 才落到 DOM，同步读取会拿到旧值。
  const before = await page.evaluate(() => {
    const c = document.querySelector('.think:not(.live) .th-caret')
    return c ? c.classList.contains('collapsed') : null
  })
  if (before === null) {
    ok('（无普通气泡可测，跳过普通 toggle 检查）')
  } else {
    await page.evaluate(() => document.querySelector('.think:not(.live) .th-caret').click())
    await page.waitForTimeout(150)
    const after = await page.evaluate(() => {
      const c = document.querySelector('.think:not(.live) .th-caret')
      return c ? c.classList.contains('collapsed') : null
    })
    if (after === null) fail('无法读取普通气泡 caret 状态')
    else if (before === after) fail('普通气泡 toggle 未改变状态（修复破坏了非 live 气泡？）')
    else ok('普通气泡 toggle 正常（修复未影响非 live 气泡）')
  }
} catch (e) {
  fail('exception: ' + (e && e.message ? e.message : e))
} finally {
  await browser.close()
}
console.log(failed ? 'THINK_COLLAPSE_LIVE_FAIL' : 'THINK_COLLAPSE_LIVE_OK')
process.exitCode = failed ? 1 : 0

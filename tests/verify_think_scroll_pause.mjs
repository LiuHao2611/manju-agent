// 创意工坊·思考流「上滑暂停自动跟随」验证（2026-09-21 三次修复回归）
//
// 用户报：生成中思考流滚动不了、看不了前面的信息。根因（已修）：
//   1) onScroll 的 `Date.now()-lastAutoScrollAt<400` 时间窗早退恒为真 → 用户滚动永远走不到
//      暂停判定，followLatest 关不掉，思考流被永久钉在底部；
//   2) loadSession 被 3s 轮询每次调用都无条件 `followLatest=running & scrollLatest()` →
//      用户上滑暂停后被每 3s 重新拽回底部。
// 修复：用户滚动意图改由 onUserScrollIntent(wheel/touchmove/keydown) 直接判定暂停；
//      loadSession 仅在 bind(开/切换会话) 或 enteredRunning(刚进入进行中) 时复位跟随与滚动。
//
// 本测试（确定性·不触发模型调用）：
//   打开一个「进行中」夹具会话（思考流长、可滚动）→ 断言自动跟随底部 →
//   鼠标上滑 → 断言「📌 跟随最新」按钮出现（已暂停）且视图上移可看历史 →
//   等待越过一个 3s 轮询周期 → 断言未被拽回底部（修复点②）→
//   滚回底部 → 断言跟随自愈恢复（按钮消失）。
//
// 依赖：tests/fixture_creative_two_rounds.py --status 进行中 --pad 8 造出的夹具会话
//       （标题含 "[夹具]"）。需要 7788/8099 在线。
// 全过打印 THINK_SCROLL_PAUSE_OK；任一失败打印 THINK_SCROLL_PAUSE_FAIL 且退出码非 0。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const FILTER = '[夹具]'
let failed = 0
const fail = (m) => { console.log('FAIL:', m); failed++ }
const ok = (m) => console.log('✓', m)
const step = (m) => console.log('·', m)

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1280, height: 960 } })
const probe = () => page.evaluate(() => {
  const b = document.querySelector('.think-list')
  if (!b) return { top: 0, bottom: 0, h: 0, ch: 0, followBtn: false, status: '' }
  const bottom = Math.max(0, b.scrollHeight - b.clientHeight)
  return {
    top: Math.round(b.scrollTop), bottom: Math.round(bottom),
    h: b.scrollHeight, ch: b.clientHeight,
    followBtn: !!document.querySelector('.follow-btn'),
    status: (document.querySelector('.wb-status') || {}).innerText || '',
  }
})

try {
  await page.goto(BASE + '/creative', { waitUntil: 'domcontentloaded' })
  await page.locator('.wb-center').first().waitFor({ state: 'visible', timeout: 20000 })

  // 打开会话库抽屉，选中夹具会话（多个同标题夹具取第一个即可，均长且进行中）
  await page.locator('.wb-btn', { hasText: '会话库' }).first().click()
  await page.locator('.lib-item').first().waitFor({ state: 'visible', timeout: 15000 })
  const n = await page.locator('.lib-item', { hasText: FILTER }).count()
  if (!n) { fail('会话库中没有标题含 "' + FILTER + '" 的夹具会话，请先运行 fixture_creative_two_rounds.py --status 进行中 --pad 8'); throw new Error('no fixture') }
  await page.locator('.lib-item', { hasText: FILTER }).first().click()
  // openSession 已自动收起抽屉（libOpen=false）；等待遮罩消失，避免它挡住思考流交互
  await page.locator('.wb-lib-mask').first().waitFor({ state: 'hidden', timeout: 8000 })

  // 等待思考流长到可滚动
  await page.waitForFunction(() => {
    const b = document.querySelector('.think-list')
    return b && b.scrollHeight > b.clientHeight + 120
  }, { timeout: 15000 })
  ok('夹具会话已加载，思考流可滚动')

  let p = await probe()
  step('加载后: ' + JSON.stringify(p))
  if (p.followBtn) fail('加载后已处于暂停态（📌 按钮可见）——预期为自动跟随')
  else ok('加载后自动跟随最新（按钮隐藏）')
  if (p.bottom - p.top > 40) fail('加载后未自动滚到最新（距底 ' + (p.bottom - p.top) + 'px）')
  else ok('加载后自动滚到最新（贴底）')

  // —— 关键：用户上滑 → 应暂停跟随，且可看历史 ——
  const box = await page.locator('.think-list').boundingBox()
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.wheel(0, -700)
  await page.waitForTimeout(400)
  p = await probe()
  step('上滑后: ' + JSON.stringify(p))
  if (!p.followBtn) fail('上滑未能暂停跟随（📌 按钮仍未出现）——旧 BUG①复发')
  else ok('上滑已暂停跟随（📌 跟随最新 按钮出现）')
  if (p.bottom - p.top <= 40) fail('上滑未改变视图（仍贴底，距底 ' + (p.bottom - p.top) + 'px）——看不到前面的信息')
  else ok('上滑后停留在历史区，可看前面的信息（距底 ' + Math.round(p.bottom - p.top) + 'px）')

  // —— 关键：越过一个 3s 轮询周期，轮询不得把视图拽回底部 ——
  await page.waitForTimeout(3600)
  p = await probe()
  step('跨 3s 轮询后: ' + JSON.stringify(p))
  if (!p.followBtn) fail('轮询期间跟随被自动恢复（按钮消失）——用户仍在上滑查看中')
  else ok('轮询期间跟随保持暂停')
  if (p.bottom - p.top <= 40) fail('3s 轮询把视图拽回底部（距底 ' + (p.bottom - p.top) + 'px）——旧 BUG②复发')
  else ok('3s 轮询未拽回底部，用户滚动位置被保留（距底 ' + Math.round(p.bottom - p.top) + 'px）')

  // —— 自愈：滚回底部 → 跟随恢复 ——
  await page.evaluate(() => { const b = document.querySelector('.think-list'); b.scrollTop = b.scrollHeight })
  await page.waitForTimeout(300)
  p = await probe()
  step('滚回底部后: ' + JSON.stringify(p))
  if (p.followBtn) fail('滚回底部后未自愈恢复跟随（📌 按钮仍在）')
  else ok('滚回底部后自动恢复跟随（自愈）')
} catch (e) {
  fail('exception: ' + (e && e.message ? e.message : e))
} finally {
  await browser.close()
}
console.log(failed ? 'THINK_SCROLL_PAUSE_FAIL' : 'THINK_SCROLL_PAUSE_OK')
process.exitCode = failed ? 1 : 0

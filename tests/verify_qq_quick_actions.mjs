// 验证：QQ 对话页「快捷操作」（2026-09-07 新增）
// 覆盖：群列表 hover 全员禁言 / 成员卡 hover 5 个操作 / 禁言时长菜单 / 黑名单管理弹层 / 消息 hover 撤回
// 判定：Playwright 真实 UI 断言（含 computed opacity，因为浮层用 opacity 过渡而非 display），
//       任何一项失败即 exit 1；通过打印 QQ_QUICK_ACTIONS_OK。
// 前置：8099 前端已 build 最新产物，8080 bridge 在线且有群数据（否则数据类断言会失败并提示环境）。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
let passed = 0
function assert(cond, msg) {
  if (!cond) throw new Error('ASSERT FAIL: ' + msg)
  passed++
  console.log('  ok:', msg)
}
async function opacity(loc) {
  // 浮层用 opacity + .15s 过渡显示，hover 后必须等过渡完成再读，否则读到中间值
  await loc.page().waitForTimeout(400)
  return parseFloat(await loc.evaluate((el) => getComputedStyle(el).opacity))
}

const browser = await chromium.launch()
try {
  const ctx = await browser.newContext({ ignoreHTTPCache: true })
  const page = await ctx.newPage()
  page.on('pageerror', (e) => console.log('  [pageerror]', e.message))
  page.on('console', (m) => {
    if (m.type() === 'error') console.log('  [console.error]', m.text().slice(0, 300))
  })

  console.log('[1] 打开对话页（/qq-bridge，默认 tab=chat）')
  await page.goto(BASE + '/qq-bridge', { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(4000)
  console.log('  url :', page.url())
  console.log('  .qq-panel:', await page.locator('.qq-panel').count(),
    ' .chat:', await page.locator('.chat').count(),
    ' box:', JSON.stringify(await page.locator('.chat').boundingBox().catch(() => null)))
  console.log('  tabs:', await page.locator('.qq-tabs button').allTextContents())
  console.log('  bridge:', (await page.locator('.qq-sub').first().innerText().catch(() => '?')).trim())
  await page.waitForSelector('.chat', { timeout: 30000 })
  assert(true, '对话页渲染成功（.chat 存在）')

  console.log('[2] 群列表数据')
  await page.waitForSelector('.side-sec .side-item', { timeout: 30000 })
  const groups = page.locator('.side-sec').first().locator('.side-item')
  const gCount = await groups.count()
  assert(gCount > 0, `「监听中的群」有数据（${gCount} 个）`)

  console.log('[3] 群列表 hover → 全员禁言按钮')
  const g0 = groups.first()
  await g0.hover()
  assert((await g0.locator('.side-act').count()) === 1, '群列表项存在全员禁言按钮')
  assert((await opacity(g0.locator('.side-act'))) > 0.9, 'hover 后全员禁言按钮可见（opacity≈1）')

  console.log('[4] 选中群 → 成员列表')
  await g0.click()
  await page.waitForSelector('.mem-row', { timeout: 30000 })
  const memCount = await page.locator('.mem-row').count()
  assert(memCount > 0, `群成员列表有数据（${memCount} 人）`)

  console.log('[5] 成员卡 hover → 5 个快捷操作')
  const mem = page.locator('.mem-row').first()
  await mem.hover()
  assert((await opacity(mem.locator('.mem-actions'))) > 0.9, 'hover 后成员操作浮层可见（opacity≈1）')
  const mBtns = await mem.locator('.mact').count()
  assert(mBtns === 5, `成员卡 5 个操作（禁言/踢人/名片/私聊/黑白），实际 ${mBtns}`)

  console.log('[6] 禁言时长菜单')
  await mem.locator('.mact').first().click() // 🚫
  await page.waitForSelector('.ban-pop', { timeout: 5000 })
  const labels = await page.locator('.ban-opt').allTextContents()
  assert(labels.length === 6, `禁言菜单 6 档（含解除禁言），实际 ${labels.length}`)
  assert(!labels.some((t) => t.includes('永久')),
    '不提供误导性的「永久禁言」（OneBot 上限 30 天，避免用户以为真能永久）')
  assert(labels.some((t) => t.includes('解除禁言')), '提供「解除禁言」入口')
  await page.locator('.chat-title').click() // 点别处关闭（ban-pop 由 document click 关闭）
  await page.waitForSelector('.ban-pop', { state: 'detached', timeout: 5000 })
  assert(true, '点击别处可关闭禁言菜单')

  console.log('[7] 黑名单管理弹层')
  await page.getByRole('button', { name: /黑名单管理/ }).click()
  await page.waitForSelector('.pop', { timeout: 5000 })
  const title = (await page.locator('.pop-t').textContent() || '').trim()
  assert(title.includes('用户黑名单'), `弹层标题正确：${title}`)
  await page.locator('.pop-mask').click({ position: { x: 5, y: 5 } })
  await page.waitForSelector('.pop-mask', { state: 'detached', timeout: 5000 })
  assert(true, '点击遮罩关闭弹层（自研弹窗，未用原生 confirm）')

  console.log('[8] 消息 hover → 撤回按钮')
  const msgCount = await page.locator('.msg-row').count()
  if (msgCount > 0) {
    const msg = page.locator('.msg-row').first()
    await msg.hover()
    assert((await opacity(msg.locator('.msg-act'))) > 0.9, 'hover 消息显示撤回按钮（opacity≈1）')
  } else {
    console.log('  skip: 当前群暂无消息记录，跳过撤回按钮断言（需在有聊天记录的群复验）')
  }

  console.log('\nQQ_QUICK_ACTIONS_OK  passed=' + passed)
} catch (e) {
  console.error('❌ ' + e.message)
  process.exitCode = 1
} finally {
  await browser.close()
}

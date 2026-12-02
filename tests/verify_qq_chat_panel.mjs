// tests/verify_qq_chat_panel.mjs
// ============================================================================
// 2026-09-07 QQ 机器人「对话」页验证：
//   - 默认落在「对话」页签
//   - 左栏能看到监听中的群
//   - 点击群后：中栏消息流（每条带时间戳）、右栏成员/群主/管理员/黑名单
//   - 无 JS 运行时错误
// ============================================================================
import { chromium } from 'playwright'
import fs from 'fs'

const BASE = 'http://127.0.0.1:8099'
const OUT_DIR = 'D:/AI/manju_agent/tests/_artifacts'
fs.mkdirSync(OUT_DIR, { recursive: true })

const results = []
function assert(cond, msg) {
  const pass = !!cond
  results.push(pass)
  console.log((pass ? '  PASS ' : '  FAIL ') + msg)
}

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
const errors = []
page.on('pageerror', (e) => errors.push(e.message))

await page.goto(BASE + '/qq-bridge', { waitUntil: 'domcontentloaded' })
await page.waitForTimeout(2500)

// 1) 默认页签 = 对话
const activeTab = (await page.locator('.qq-tabs button.active').first().textContent().catch(() => '')) || ''
assert(activeTab.includes('对话'), '默认页签为「对话」（当前：' + activeTab.trim() + '）')

// 2) 左栏有群
const sideItems = await page.locator('.chat-side .side-item').count()
assert(sideItems > 0, '左栏群/会话条目数 ' + sideItems)

// 3) 打开有消息的会话：优先「最近会话」第一条，否则退回第一个监听群
const convSec = page.locator('.chat-side .side-sec.grow')
const convCount = await convSec.locator('.side-item').count()
if (convCount > 0) await convSec.locator('.side-item').first().click()
else await page.locator('.chat-side .side-sec').first().locator('.side-item').first().click()
await page.waitForTimeout(3000)

// 4) 右栏成员 + 群主标记
const memberRows = await page.locator('.chat-info .info-row').count()
assert(memberRows > 0, '右栏成员条目数 ' + memberRows)
const ownerBadge = await page.locator('.chat-info .role.owner').count()
assert(ownerBadge > 0, '右栏出现「群主」标记 ' + ownerBadge)

// 5) 消息流 + 时间戳
const msgRows = await page.locator('.msg-row').count()
const tsCount = await page.locator('.bubble-ts').count()
assert(msgRows > 0 && tsCount >= msgRows, `消息 ${msgRows} 条，时间戳 ${tsCount} 个`)
const avatars = await page.locator('.msg-ava').count()
assert(avatars > 0, '消息带头像 ' + avatars)

// 6) 分页元信息：顶部提示条存在（加载中 / 已经到最前面）
const loadTip = await page.locator('.load-tip').count()
assert(loadTip > 0, '存在分页提示条（无更多/加载中）')

// 7) 成员筛选：全部 / 管理 / 黑名单
const filterTabs = await page.locator('.mem-tabs button').count()
assert(filterTabs === 3, '成员角色筛选 3 个：' + filterTabs)

// 8) 气泡小三角（::after 有内容）
const arrow = await page.evaluate(() => {
  const b = document.querySelector('.bubble')
  if (!b) return ''
  return getComputedStyle(b, '::after').borderRightColor || ''
})
assert(!!arrow && arrow !== 'rgba(0, 0, 0, 0)', '气泡有小三角 ' + arrow)

await page.screenshot({ path: OUT_DIR + '/qq_chat_panel.png' })

assert(errors.length === 0, '无 JS 错误' + (errors.length ? '：' + errors.join(' | ') : ''))

await browser.close()
const failed = results.filter((x) => !x).length
console.log(failed ? `\n${failed} 项失败` : '\n全部通过')
process.exit(failed ? 1 : 0)

/**
 * 创意工坊 · 技能下沉（顶部栏 → 底部输入框「＋」展开器）端到端验收
 * ---------------------------------------------------------------
 * 需求原文（2026-09-21 用户）：「顶部栏展示过多，不用显示技能，放到底部对话输入框里，
 *   点击+符号可展开查看已有技能」。
 *
 * 语义依据：
 *   - 技能 / 连接器 chip 由**当前角色**决定（roles.skills_json / roles.mcp_json
 *     → /creative/skills、/creative/mcp 注册表），此前平铺在顶部 .wb-presets 里；
 *   - 现在收进输入框左下角 .cb-plus（.chat-box 内），点击向上弹出 .sk-pop 查看「已有技能」；
 *   - 顶部栏保留角色下拉 .su-role（决定技能/连接器的唯一入口）。
 *
 * 机器判定：全部断言 + 非零退出码（SKILL_EXPANDER_OK / SKILL_EXPANDER_FAIL）。
 * 零模型调用：只用 /creative/skills、/creative/roles、/creative/mcp 纯数据接口。
 * 只读：不创建/修改/删除任何会话或角色数据。
 *
 * 覆盖：
 *   [1] 顶部栏已无技能/连接器 chip，且角色下拉仍在（入口不丢）
 *   [2] 「＋」按钮位于输入框内（.chat-box 后代）且默认不展开
 *   [3] 点「＋」→ 展开「已有技能」：技能 chip 与当前角色 skills_json 完全一致
 *   [4] 连接器区与当前角色 mcp_json 一致（含空态处理）
 *   [5] 展开状态下顶部栏仍然没有 chip（技能确实只在输入框里）
 *   [6] 点外部收起；再点「＋」可再次展开（双向可逆）
 *   [7] 全程无 JS 报错
 *
 * 用法：node tests/verify_workbench_skill_expander.mjs
 */
import { chromium } from 'playwright'

const BASE = process.env.MANJU_WEB || 'http://127.0.0.1:8099'
const API = process.env.MANJU_API || 'http://127.0.0.1:7788/api/v1'

let pass = 0
const fails = []
function check(cond, msg) {
  if (cond) { pass++; console.log('  ✓ ' + msg) } else { fails.push(msg); console.log('  ✗ ' + msg) }
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

async function jget(page, path) {
  const r = await page.request.get(API + path)
  const b = await r.json().catch(() => ({}))
  return b && b.data !== undefined ? b.data : b
}
const items = (d) => (d && d.items) || []

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage()
const jsErrors = []
page.on('pageerror', (e) => jsErrors.push(e.message))
page.on('console', (m) => { if (m.type() === 'error') jsErrors.push('console: ' + m.text()) })

const POPUP = '.sk-pop'
const PLUS = '.chat-box .cb-plus'
const popupVisible = (p) => p.locator(POPUP).isVisible().catch(() => false)

console.log('[1] 进入创意工坊 → 创作工作台')
await page.goto(BASE + '/creative', { waitUntil: 'domcontentloaded' })
await page.waitForTimeout(8000)
await page.evaluate(() => { document.querySelectorAll('.cd-mask').forEach((m) => m.remove()) }).catch(() => {})
await page.waitForSelector('.tabs', { timeout: 15000 })
await page.locator('.tab', { hasText: '创作工作台' }).click()
await page.waitForSelector('.su-role', { state: 'visible', timeout: 10000 })
await page.waitForSelector('.chat-box', { timeout: 8000 })

// —— 顶部栏：chip 已移除，角色下拉保留 ——
const topChips = await page.locator('.wb-presets .ro-sk, .wb-presets .ro-mc, .wb-top .ro-sk, .wb-top .ro-mc').count()
check(topChips === 0, '[1] 顶部栏不再平铺技能/连接器 chip（实际 ' + topChips + ' 个）')
check((await page.locator('.wb-presets .su-role').count()) >= 1, '[1] 顶部栏仍保留角色下拉（技能入口不丢）')

console.log('[2] 「＋」按钮在输入框内，且默认不展开')
check((await page.locator(PLUS).count()) === 1, '[2] 输入框 .chat-box 内存在唯一「＋」按钮')
check(await page.locator(PLUS).isVisible(), '[2] 「＋」按钮可见')
check(await page.locator('.cb-tools .sk-exp').locator('xpath=ancestor::div[contains(@class,"chat-box")]').count() >= 1,
  '[2] 「＋」展开器确是输入框 .chat-box 的后代（技能放在了对话输入框里）')
check(!(await popupVisible(page)), '[2] 默认不展开（点「＋」才展开）')
// 「＋」贴在输入框左下角（与右下角发送键同一水平带）
const geo = await page.evaluate(() => {
  const box = document.querySelector('.chat-box').getBoundingClientRect()
  const plus = document.querySelector('.chat-box .cb-plus').getBoundingClientRect()
  return { boxLeft: box.left, boxBottom: box.bottom, boxH: box.height, plusLeft: plus.left, plusBottom: plus.bottom }
})
check(geo.plusLeft - geo.boxLeft < 40, '[2] 「＋」在输入框左侧（偏移 ' + Math.round(geo.plusLeft - geo.boxLeft) + 'px）')
check(geo.boxBottom - geo.plusBottom < 20, '[2] 「＋」在输入框底部（距底 ' + Math.round(geo.boxBottom - geo.plusBottom) + 'px）')

console.log('[3] 点「＋」→ 展开「已有技能」并与当前角色数据一致')
const allSkills = items(await jget(page, '/creative/skills'))
const allRoles = items(await jget(page, '/creative/roles'))
const allMcp = items(await jget(page, '/creative/mcp/servers'))
const skName = new Map(allSkills.map((s) => [s.skill_id, s.name]))
const mcpName = new Map(allMcp.map((m) => [m.server_id, m.name]))
check(allSkills.length > 0 && allRoles.length > 0, '[3] 前置：技能/角色注册表可读（技能 ' + allSkills.length + ' · 角色 ' + allRoles.length + '）')

await page.locator(PLUS).click()
await page.waitForSelector(POPUP, { state: 'visible', timeout: 5000 })
check(true, '[3] 点「＋」后 .sk-pop 展开')
const headText = (await page.locator(POPUP + ' .skp-head').innerText()).trim()
check(headText.includes('已有技能'), '[3] 面板标题为「已有技能」（实际：' + headText.replace(/\s+/g, ' ') + '）')

// 面板里显示的角色名 → 反查该角色，得到期望的技能/连接器集合（角色无关的强断言）
const roleLabel = (await page.locator(POPUP + ' .skp-role').innerText()).trim()
const role = allRoles.find((r) => roleLabel.includes(r.name)) || null
check(!!role, '[3] 面板标注了当前角色（实际：' + roleLabel + '）')

if (role) {
  const expectSkills = (role.skills_json || []).map((id) => skName.get(id)).filter(Boolean)
  const chips = (await page.locator(POPUP + ' .skp-chips .ro-sk').allTextContents()).map((t) => t.trim())
  const missing = expectSkills.filter((n) => !chips.includes(n))
  const extra = chips.filter((n) => !expectSkills.includes(n))
  check(expectSkills.length === chips.length && missing.length === 0 && extra.length === 0,
    '[3] 技能 chip 与角色「' + role.name + '」skills_json 完全一致（期望 ' + expectSkills.length +
    ' / 实际 ' + chips.length + '；缺失：' + (missing.join('、') || '无') + '；多余：' + (extra.join('、') || '无') + '）')

  const expectMcp = (role.mcp_json || []).map((id) => mcpName.get(id)).filter(Boolean)
  const mcpChips = (await page.locator(POPUP + ' .skp-chips .ro-mc').allTextContents()).map((t) => t.trim().replace(/^🔌\s*/, ''))
  const mcpMissing = expectMcp.filter((n) => !mcpChips.includes(n))
  check(expectMcp.length === mcpChips.length && mcpMissing.length === 0,
    '[4] 连接器 chip 与角色 mcp_json 一致（期望 ' + expectMcp.length + ' / 实际 ' + mcpChips.length +
    '；缺失：' + (mcpMissing.join('、') || '无') + '）')
} else {
  check(false, '[3] 取不到当前角色 → 无法比对技能集合（面板：' + roleLabel + '）')
}

console.log('[5] 展开状态下顶部栏仍然没有 chip')
const topChipsOpen = await page.locator('.wb-presets .ro-sk, .wb-presets .ro-mc, .wb-top .ro-sk, .wb-top .ro-mc').count()
check(topChipsOpen === 0, '[5] 技能只在输入框面板里，顶部栏始终为空（实际 ' + topChipsOpen + ' 个）')

console.log('[6] 点外部收起 + 再点「＋」可再展开（双向可逆）')
await page.locator('.wb-title').click()
await page.waitForTimeout(600)
check(!(await popupVisible(page)), '[6] 点击面板外 → 自动收起')
await page.locator(PLUS).click()
await page.waitForSelector(POPUP, { state: 'visible', timeout: 4000 })
check(await popupVisible(page), '[6] 再点「＋」→ 可再次展开')
await page.locator(PLUS).click()
await page.waitForTimeout(400)
check(!(await popupVisible(page)), '[6] 再点一次「＋」→ 收起（toggle 双向）')

console.log('[7] 无 JS 报错')
check(jsErrors.length === 0, '[7] 全程无 JS 报错' + (jsErrors.length ? '：' + jsErrors.slice(0, 3).join(' | ') : ''))

await browser.close()
if (fails.length) {
  console.error('\n=== SKILL_EXPANDER_FAIL (' + fails.length + ' 项未通过) ===')
  fails.forEach((f) => console.error('  - ' + f))
  process.exit(1)
}
console.log('\n=== SKILL_EXPANDER_OK （' + pass + ' 项通过）===')
process.exit(0)

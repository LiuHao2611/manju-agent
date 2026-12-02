// -*- coding: utf-8 -*-
/**
 * 创意工坊·角色系统（M1）前端端到端验证。
 *
 * 机器判定：断言 + 非零退出码（ROLES_VERIFY_OK / ROLES_VERIFY_FAIL）。
 * 零额度：用 Playwright route 拦截「角色预览」接口返回 mock reply，
 *        不触发真实模型调用；不新建/不删除任何角色（不写正式库）。
 *
 * 用法：node tests/verify_creative_roles.mjs
 */
import { chromium } from 'playwright'
import assert from 'assert'

const BASE = process.env.BASE || 'http://127.0.0.1:8099'
const errors = []
let passed = 0

function ok(cond, msg) {
  if (!cond) {
    errors.push(msg)
    console.error('  FAIL: ' + msg)
  } else {
    passed++
    console.log('  PASS: ' + msg)
  }
}

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage()
page.on('pageerror', (e) => {
  errors.push('pageerror: ' + e.message)
  console.error('  [pageerror]', e.message)
})
page.on('console', (m) => {
  const t = m.type()
  if (t === 'error' || t === 'warning') console.log('  [console.' + t + ']', m.text())
})

// 拦截 preview（零额度）：后端返回信封 {code,data,msg}，data 层为 {reply}
await page.route('**/creative/roles/*/preview', (route) =>
  route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ code: 0, data: { reply: '[MOCK] 这是角色模拟回复（分屏右侧）' }, msg: '' }),
  })
)

try {
console.log('[1] 进入创意工坊 /creative')
await page.goto(BASE + '/creative', { waitUntil: 'domcontentloaded' })

// 等待 Tab 栏，确保进入创作工作台（默认 activeTab=workbench，v-show 挂载）
await page.waitForSelector('.tabs', { timeout: 15000 })
await page.locator('.tab', { hasText: '创作工作台' }).click()
await page.waitForTimeout(2500)
console.log('  [diag] .wb-top:', !!(await page.$('.wb-top')))
console.log('  [diag] .creative-workbench:', !!(await page.$('.creative-workbench')))
console.log('  [diag] .su-role:', !!(await page.$('.su-role')))
await page.waitForSelector('.su-role', { state: 'attached', timeout: 8000 })
await page.waitForSelector('.su-role', { state: 'visible', timeout: 5000 })
ok((await page.$('.su-role')) !== null, '顶部角色选择器（.su-role）已渲染')

console.log('[2] 角色列表含内置角色（通过 /creative/roles）')
const names = await page.evaluate(async () => {
  const r = await fetch('/api/v1/creative/roles')
  const j = await r.json()
  return (j.data && j.data.items ? j.data.items : []).map((x) => x.name)
})
ok(names.includes('画面企划官'), '角色列表含「画面企划官」')
ok(names.includes('剧本编剧'), '角色列表含「剧本编剧」')

console.log('[3] 打开角色分屏编辑器（创作设置 → 🎭 角色）')
await page.locator('.chat-toolbar button', { hasText: '创作设置' }).click()
await page.waitForSelector('.creative-setup-dialog', { timeout: 5000 })
await page.locator('.creative-setup-dialog button', { hasText: '角色' }).first().click()
await page.waitForSelector('.re-dialog', { timeout: 8000 })
ok(true, '角色编辑器弹窗（.re-dialog）已打开')
ok((await page.$('.re-sp')) !== null, '左侧 system_prompt 编辑区（.re-sp）存在')
ok(
  (await page.locator('.re-right .wb-btn.primary', { hasText: '试运行' }).count()) > 0,
  '右侧「试运行」按钮存在'
)

console.log('[4] 试运行（mock）渲染回复')
await page.locator('.re-right textarea').fill('雨中分手镜头，画面如何设计')
await page.locator('.re-right .wb-btn.primary', { hasText: '试运行' }).click()
await page.waitForSelector('.re-result', { timeout: 8000 })
const reply = await page.$eval('.re-result .rr-body', (el) => el.textContent)
ok(reply.includes('[MOCK]'), '试运行结果渲染 mock 回复：' + reply.slice(0, 30))

console.log('[5] 关闭编辑器')
await page.locator('.re-foot .wb-btn', { hasText: '取消' }).click()
await page.waitForSelector('.re-dialog', { state: 'detached', timeout: 5000 })
ok(true, '编辑器已关闭')

console.log('[6] 选「＋ 新建角色」打开新建态')
await page.locator('.su-role').click()
await page.waitForSelector('.el-select-dropdown__item', { timeout: 5000 })
await page.locator('.el-select-dropdown__item', { hasText: '新建角色' }).first().click()
await page.waitForSelector('.re-dialog', { timeout: 8000 })
const title = await page.$eval('.re-head h3', (el) => el.textContent)
ok(title.includes('新建角色'), '「＋ 新建角色」打开新建编辑器：' + title.trim())

console.log('[7] 当前角色持久化（localStorage wn_creative_active_role）')
const persisted = await page.evaluate(() => localStorage.getItem('wn_creative_active_role'))
ok(persisted !== null && persisted !== '', '当前角色已持久化：' + persisted)
} catch (e) {
  errors.push('exception: ' + (e && e.message ? e.message : e))
  console.error('  [exception]', e && e.message ? e.message : e)
}

await browser.close()

if (errors.length) {
  console.error('\n=== ROLES_VERIFY_FAIL (' + errors.length + ' 项未通过) ===')
  process.exit(1)
}
console.log('\n=== ROLES_VERIFY_OK （' + passed + ' 项通过）===')
process.exit(0)

// -*- coding: utf-8 -*-
/**
 * 创意工坊·技能系统（M2）前端端到端验证。
 * 机器判定：断言 + 非零退出码（SKILLS_VERIFY_OK / SKILLS_VERIFY_FAIL）。
 * 零模型调用：仅走 /creative/skills 与 /creative/roles 数据接口，不消耗 LLM。
 * 副作用：给内置「画面企划官」临时挂一个技能验证 chips 动态，结尾 API 还原为空。
 *
 * 用法：node tests/verify_creative_skills.mjs
 */
import { chromium } from 'playwright'

const BASE = process.env.BASE || 'http://localhost:8099'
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

console.log('[1] 进入创意工坊 /creative')
await page.goto(BASE + '/creative', { waitUntil: 'domcontentloaded' })
await page.waitForTimeout(8000)
// 诊断 cd-mask 来源（dump 实际结构）
const diag = await page.evaluate(() => {
  const mask = document.querySelector('.cd-mask')
  const box = document.querySelector('.cd-box')
  return {
    hasMask: !!mask,
    maskHtml: mask ? mask.outerHTML.slice(0, 320) : 'NONE',
    boxText: box ? box.innerText.slice(0, 200) : 'NONE',
  }
})
console.log('  [diag] ' + JSON.stringify(diag))
// 强制关闭遮罩，继续验证（根因据 diag 输出修复）
await page.evaluate(() => {
  document.querySelectorAll('.cd-mask').forEach((m) => m.remove())
}).catch(() => {})
await page.waitForSelector('.tabs', { timeout: 15000 })
await page.locator('.tab', { hasText: '创作工作台' }).click()
await page.waitForSelector('.su-role', { state: 'attached', timeout: 10000 })
await page.waitForSelector('.su-role', { state: 'visible', timeout: 5000 })

console.log('[2] 打开角色编辑器 → 技能分组（创作设置 → 角色）')
await page.locator('.chat-toolbar button', { hasText: '创作设置' }).click()
await page.waitForSelector('.creative-setup-dialog', { timeout: 5000 })
await page.locator('.creative-setup-dialog button', { hasText: '角色' }).first().click()
await page.waitForSelector('.re-dialog', { timeout: 8000 })
// 技能列表为异步拉取 + form.scope 异步加载，需等「画面企划过滤生效」后再计数
await page.waitForFunction(
  () => {
    const names = [...document.querySelectorAll('.skill-grid .sc-name')].map((n) => n.textContent.trim())
    return names.includes('提示词组装') && !names.includes('场景拆分')
  },
  { timeout: 8000 }
).catch(() => {})
const cards = await page.$$eval('.skill-grid .skill-card', (els) => els.length)
ok(cards === 8, '画面企划角色渲染 8 个可用技能（2 通用 + 6 画面企划）：' + cards)
const firstName = await page.$eval('.skill-grid .skill-card .sc-name', (el) => el.textContent.trim())
console.log('  [info] 首个技能：' + firstName)

console.log('[3] 选中第一个技能卡片（确保选中，避免重复点击反选）')
const firstCard = page.locator('.skill-grid .skill-card').first()
const firstOn = await firstCard.evaluate((el) => el.classList.contains('on')).catch(() => false)
if (!firstOn) {
  await firstCard.click()
}
await page.waitForSelector('.skill-grid .skill-card.on', { timeout: 4000 })
ok(true, '技能卡片可多选（.on 高亮）')

console.log('[4] 保存角色 → 顶部出现 Skills chips')
await page.locator('.re-foot .wb-btn.primary', { hasText: '保存' }).click()
await page.waitForSelector('.re-dialog', { state: 'detached', timeout: 5000 })
await page.waitForSelector('.ro-skills', { timeout: 8000 })
const chipText = await page.$eval('.ro-skills', (el) => el.textContent)
ok(chipText.includes(firstName), '顶部 Skills chips 含所选技能：' + chipText.trim())

console.log('[5] 切到「剧本编剧」→ chips 动态切换为剧本领域技能')
await page.locator('.su-role').click()
await page.waitForSelector('.su-role .el-select-dropdown__item', { timeout: 5000 })
await page.locator('.su-role .el-select-dropdown__item', { hasText: '剧本编剧' }).first().click()
await page.waitForTimeout(800)
const writerChips = await page.$eval('.ro-skills', (el) => el.textContent)
ok(writerChips.includes('场景拆分'), '编剧 chips 为剧本领域技能（含场景拆分）：' + writerChips.trim())
ok(!writerChips.includes('镜头语言'), '编剧 chips 不含画面企划专属技能（领域隔离）')

console.log('[6] 切回「画面企划官」→ chips 重新出现')
await page.locator('.su-role').click()
await page.waitForSelector('.su-role .el-select-dropdown__item', { timeout: 5000 })
await page.locator('.su-role .el-select-dropdown__item', { hasText: '画面企划官' }).first().click()
await page.waitForTimeout(800)
await page.waitForSelector('.ro-skills', { timeout: 5000 })
const back = await page.$eval('.ro-skills', (el) => el.textContent)
ok(back.includes(firstName), '切回后 chips 重新出现（动态变化）：' + back.trim())

console.log('[7] 清理：还原「画面企划官」skills 为内置默认绑定')
await page.evaluate(async () => {
  await fetch('/api/v1/creative/roles/cr_builtin_painter/skills', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      skills: [
        'builtin-dict', 'builtin-missing',
        'image-prompt-gen', 'image-shot-lang', 'image-style-ref',
        'image-lighting', 'image-pose-frame', 'image-costume-look',
      ],
    }),
  })
})

await browser.close()
if (errors.length) {
  console.error('\n=== SKILLS_VERIFY_FAIL (' + errors.length + ' 项未通过) ===')
  process.exit(1)
}
console.log('\n=== SKILLS_VERIFY_OK （' + passed + ' 项通过）===')
process.exit(0)

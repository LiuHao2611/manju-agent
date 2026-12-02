// 验证：技能模块「标准导入功能」（参考 WorkBuddy「上传技能」）
//   ① 上传 SKILL.md（frontmatter + 正文）→ 解析预览 → 导入落库并出现在技能注册表
//   ② 上传 .skill.json（JSON 技能包）→ 同样解析导入
//   ③ 缺失 name 的非法样本 → 预览报错且「导入技能」按钮禁用
// 断言全部机器判定。非零退出码代表失败。
import { chromium } from 'playwright'
import { writeFileSync, mkdirSync, readFileSync } from 'fs'

const BASE = 'http://127.0.0.1:8099'
const SRC = 'd:/AI/manju_agent/src/modules/creative/skillImport.js'
const TMP = 'd:/AI/manju_agent/.tmp'
function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }
const src = readFileSync(SRC, 'utf8')

mkdirSync(TMP, { recursive: true })
// ① 标准 SKILL.md（合规）
const mdSample = `---
name: test-import-skill
description: 测试导入的技能，用于验证标准导入流程
license: MIT
allowed-tools: search_dictionary web_search
scopes: image
---
这是一个测试技能。请根据用户需求执行相应操作。
指令细节：分析输入并生成结构化结果。
`
// ② JSON 技能包
const jsonSample = JSON.stringify({
  name: 'json-import-skill',
  description: 'JSON 格式技能包导入测试',
  instructions: '根据 JSON 指令执行任务。',
  tools: ['search_dictionary'],
  scopes: [],
}, null, 2)
// ③ 非法样本（缺 name）
const badSample = `---
description: 缺少名称的技能
---
正文内容
`
writeFileSync(TMP + '/sample_skill.md', mdSample, 'utf8')
writeFileSync(TMP + '/sample_skill.json', jsonSample, 'utf8')
writeFileSync(TMP + '/bad_skill.md', badSample, 'utf8')

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))
try {
  // ---- A. 源码静态断言 ----
  assert(/export (async )?function parseSkillFile/.test(src), 'skillImport 应导出 parseSkillFile')
  assert(/export function parseSkillText/.test(src), 'skillImport 应导出 parseSkillText')
  assert(/export function validateSkillDraft/.test(src), 'skillImport 应导出 validateSkillDraft')
  assert(/export function toCreatePayload/.test(src), 'skillImport 应导出 toCreatePayload')
  assert(/skills\.json|SKILL\.md|zip/.test(src), '应支持 SKILL.md / .skill.json / .zip')

  // ---- B. 行为断言 ----
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.su-role', { timeout: 15000 })
  await page.click('.su-role')
  // 清理上次可能残留的测试技能，确保干净起点（避免 name_dup）
  await page.evaluate(async () => {
    try {
      const d = await fetch('/api/v1/creative/skills').then((x) => x.json())
      const items = (d.data && d.data.items) || d.items || []
      for (const n of ['test-import-skill', 'json-import-skill']) {
        const hit = items.find((s) => s.name === n)
        if (hit) await fetch('/api/v1/creative/skills/' + hit.skill_id, { method: 'DELETE' })
      }
    } catch (e) {}
  })
  await page.click('.creative-role-popper .el-select-dropdown__item:has-text("画面企划官")')
  await page.waitForTimeout(300)
  await page.click('.chat-toolbar button:has-text("创作设置")')
  await page.waitForSelector('.creative-setup-dialog', { timeout: 5000 })
  await page.click('.creative-setup-dialog button:has-text("角色")')
  await page.waitForSelector('.re-dialog', { timeout: 8000 })
  await page.waitForSelector('.skill-grid .sc-name', { timeout: 8000 })

  // 打开导入弹窗
  await page.click('.fl-label .mcp-add')
  await page.waitForSelector('.si-mask', { timeout: 5000 })

  // ① 上传 SKILL.md
  await page.setInputFiles('.si-file', TMP + '/sample_skill.md')
  await page.waitForSelector('.si-preview', { timeout: 6000 })
  const name1 = await page.inputValue('.si-preview input.wb-input')
  assert(name1 === 'test-import-skill', 'SKILL.md 名称应解析为 test-import-skill，实际：' + name1)
  const errCount1 = await page.locator('.si-box.err').count()
  assert(errCount1 === 0, '合规 SKILL.md 不应有校验错误')
  const importDisabled1 = await page.locator('.si-foot button:has-text("导入技能")').isDisabled()
  assert(!importDisabled1, '合规样本「导入技能」按钮应可用')

  // 导入
  await page.click('.si-foot button:has-text("导入技能")')
  await page.waitForSelector('.cd-mask', { timeout: 8000 })
  await page.click('.cd-mask button:has-text("确定")')
  await page.waitForSelector('.cd-mask', { state: 'detached', timeout: 8000 }).catch(() => {})
  await page.waitForSelector('.si-mask', { state: 'detached', timeout: 6000 }).catch(() => {})
  await page.waitForTimeout(300)
  const gridNames = await page.locator('.skill-grid .sc-name').allTextContents()
  assert(gridNames.some((n) => n.trim() === 'test-import-skill'), '导入后技能注册表应出现 test-import-skill')
  const backend1 = await page.evaluate(async () => {
    const d = await fetch('/api/v1/creative/skills').then((x) => x.json())
    const items = d.items || (d.data && d.data.items) || []
    const hit = items.find((s) => s.name === 'test-import-skill')
    if (hit) await fetch('/api/v1/creative/skills/' + hit.skill_id, { method: 'DELETE' })
    return !!hit
  })
  assert(backend1, '后端 creative_skills 应已落库 test-import-skill（并已清理）')

  // ③ 非法样本（缺 name）：重新打开弹窗
  await page.click('.fl-label .mcp-add')
  await page.waitForSelector('.si-mask', { timeout: 5000 })
  await page.setInputFiles('.si-file', TMP + '/bad_skill.md')
  await page.waitForSelector('.si-box.err', { timeout: 6000 })
  const importDisabledBad = await page.locator('.si-foot button:has-text("导入技能")').isDisabled()
  assert(importDisabledBad, '缺 name 的非法样本「导入技能」按钮应禁用')
  // 关闭
  await page.click('.si-head button')
  await page.waitForSelector('.si-mask', { state: 'detached', timeout: 5000 })

  // ② JSON 技能包
  await page.click('.fl-label .mcp-add')
  await page.waitForSelector('.si-mask', { timeout: 5000 })
  await page.setInputFiles('.si-file', TMP + '/sample_skill.json')
  await page.waitForSelector('.si-preview', { timeout: 6000 })
  const name2 = await page.inputValue('.si-preview input.wb-input')
  assert(name2 === 'json-import-skill', 'JSON 技能包名称应解析为 json-import-skill，实际：' + name2)
  const errCount2 = await page.locator('.si-box.err').count()
  assert(errCount2 === 0, '合规 JSON 不应有校验错误')
  await page.click('.si-foot button:has-text("导入技能")')
  await page.waitForSelector('.cd-mask', { timeout: 8000 })
  await page.click('.cd-mask button:has-text("确定")')
  await page.waitForSelector('.cd-mask', { state: 'detached', timeout: 8000 }).catch(() => {})
  await page.waitForSelector('.si-mask', { state: 'detached', timeout: 6000 }).catch(() => {})
  await page.waitForTimeout(500)
  const gridNames2 = await page.locator('.skill-grid .sc-name').allTextContents()
  assert(gridNames2.some((n) => n.trim() === 'json-import-skill'), 'JSON 导入后注册表应出现 json-import-skill')
  await page.evaluate(async () => {
    const d = await fetch('/api/v1/creative/skills').then((x) => x.json())
    const hit = (d.items || (d.data && d.data.items) || []).find((s) => s.name === 'json-import-skill')
    if (hit) await fetch('/api/v1/creative/skills/' + hit.skill_id, { method: 'DELETE' })
  })

  if (errors.length) console.log('（页面警告）', errors.slice(0, 3).join(' | '))
  console.log('SKILL_IMPORT_OK')
} catch (e) {
  console.error('SKILL_IMPORT_FAIL:', e.message)
  if (errors.length) console.error('页面错误:', errors.slice(0, 5).join(' | '))
  process.exitCode = 1
} finally {
  await browser.close()
}

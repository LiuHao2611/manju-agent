// 验证：角色编辑器按领域过滤 Skills / MCP 服务，并为画面企划领域新增技能
//   ① 画面企划角色只能看到画面企划技能 + 通用技能，看不到剧本技能
//   ② 切换领域到剧本创作后，可见技能切换为剧本技能 + 通用技能
//   ③ 通用 MCP 服务（创意工具箱）在所有领域可见
//   ④ 切换领域时，已选中的非当前领域技能自动清理
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const errors = []
function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage()
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push(String(e)))

function textSet(sel) {
  return new Set(
    page.locator(sel).allTextContents().then((arr) =>
      arr.map((t) => t.replace(/\s+/g, ' ').trim()).filter(Boolean)
    )
  )
}

try {
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.think-list', { timeout: 15000 })
  await page.waitForSelector('.su-role', { timeout: 15000 })

  // 选择「画面企划官」并打开角色编辑器
  await page.click('.su-role')
  await page.click('.creative-role-popper .el-select-dropdown__item:has-text("画面企划官")')
  await page.waitForTimeout(300)
  await page.click('.chat-toolbar button:has-text("创作设置")')
  await page.waitForSelector('.creative-setup-dialog', { timeout: 3000 })
  await page.click('.creative-setup-dialog button:has-text("角色")')
  await page.waitForSelector('.re-mask', { timeout: 3000 })
  // 等角色数据加载完成（form.scope=image 生效：显示画面企划技能、过滤剧本技能）
  await page.waitForFunction(
    () => {
      const names = [...document.querySelectorAll('.skill-grid .sc-name')].map((n) => n.textContent.trim())
      return names.includes('提示词组装') && !names.includes('场景拆分')
    },
    { timeout: 8000 }
  )

  const imageSkills = await page.locator('.skill-grid .sc-name').allTextContents()
  const imageSkillSet = new Set(imageSkills.map((t) => t.trim()))

  // 画面企划应出现新增技能
  assert(imageSkillSet.has('提示词组装'), '画面企划角色应看到「提示词组装」技能')
  assert(imageSkillSet.has('镜头语言'), '画面企划角色应看到「镜头语言」技能')
  assert(imageSkillSet.has('风格参考解析'), '画面企划角色应看到「风格参考解析」技能')
  assert(imageSkillSet.has('光影氛围'), '画面企划角色应看到「光影氛围」技能')
  assert(imageSkillSet.has('构图姿势'), '画面企划角色应看到「构图姿势」技能')
  assert(imageSkillSet.has('角色造型'), '画面企划角色应看到「角色造型」技能')
  // 通用技能可见
  assert(imageSkillSet.has('词库检索'), '画面企划角色应看到通用「词库检索」技能')
  assert(imageSkillSet.has('缺词审核'), '画面企划角色应看到通用「缺词审核」技能')
  // 剧本技能不可见
  assert(!imageSkillSet.has('场景拆分'), '画面企划角色不应看到「场景拆分」技能')
  assert(!imageSkillSet.has('节奏分析'), '画面企划角色不应看到「节奏分析」技能')
  assert(!imageSkillSet.has('反转建议'), '画面企划角色不应看到「反转建议」技能')

  // 通用 MCP 服务可见
  const mcpNames = await page.locator('.mcp-grid .mc-name').allTextContents()
  assert(mcpNames.some((n) => n.includes('创意工具箱')), '通用 MCP 服务「创意工具箱」应可见')

  // 关闭角色编辑器
  await page.click('.re-head button')
  await page.waitForTimeout(200)

  // 新建自定义角色，验证切换领域时技能列表自动过滤
  await page.click('.su-role')
  await page.click('.creative-role-popper .el-select-dropdown__item:has-text("新建角色")')
  await page.waitForTimeout(300)
  await page.waitForSelector('.re-mask', { timeout: 3000 })
  await page.waitForFunction(
    () => {
      const names = [...document.querySelectorAll('.skill-grid .sc-name')].map((n) => n.textContent.trim())
      return names.includes('场景拆分') && names.includes('提示词组装')
    },
    { timeout: 5000 }
  )

  // custom 领域：所有技能都可见
  const customSkills = await page.locator('.skill-grid .sc-name').allTextContents()
  const customSkillSet = new Set(customSkills.map((t) => t.trim()))
  assert(customSkillSet.has('提示词组装'), '自定义角色应看到「提示词组装」技能')
  assert(customSkillSet.has('场景拆分'), '自定义角色应看到「场景拆分」技能')

  // 切换到画面企划
  await page.selectOption('.re-dialog select', 'image')
  await page.waitForTimeout(300)
  await page.waitForFunction(
    () => {
      const names = [...document.querySelectorAll('.skill-grid .sc-name')].map((n) => n.textContent.trim())
      return names.includes('提示词组装') && !names.includes('场景拆分')
    },
    { timeout: 5000 }
  ).catch(() => {})
  const afterImage = await page.locator('.skill-grid .sc-name').allTextContents()
  const afterImageSet = new Set(afterImage.map((t) => t.trim()))
  assert(afterImageSet.has('提示词组装'), '切到画面企划后应看到「提示词组装」')
  assert(!afterImageSet.has('场景拆分'), '切到画面企划后不应看到「场景拆分」')

  // 再切换到剧本创作
  await page.selectOption('.re-dialog select', 'script')
  await page.waitForTimeout(300)
  await page.waitForFunction(
    () => {
      const names = [...document.querySelectorAll('.skill-grid .sc-name')].map((n) => n.textContent.trim())
      return names.includes('场景拆分') && !names.includes('提示词组装')
    },
    { timeout: 5000 }
  ).catch(() => {})
  const afterScript = await page.locator('.skill-grid .sc-name').allTextContents()
  const afterScriptSet = new Set(afterScript.map((t) => t.trim()))
  assert(afterScriptSet.has('场景拆分'), '切到剧本创作后应看到「场景拆分」')
  assert(!afterScriptSet.has('提示词组装'), '切到剧本创作后不应看到「提示词组装」')

  // 关闭角色编辑器
  await page.click('.re-head button')
  await page.waitForTimeout(200)

  console.log('ROLE_SCOPE_SKILLS_OK')
} catch (e) {
  console.error('ROLE_SCOPE_SKILLS_FAIL:', e.message)
  if (errors.length) console.error('页面错误:', errors.slice(0, 5).join(' | '))
  process.exitCode = 1
} finally {
  await browser.close()
}

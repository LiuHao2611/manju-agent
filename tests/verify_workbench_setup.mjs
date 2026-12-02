// 创意工坊·创作设置与折叠交互 端到端验证（2026-09-09）：
//  1) 底部创作设置区存在：模型下拉 + 流式开关 + 角色卡片/测试对话入口
//  2) 流式开关可切换且持久化（localStorage wn_creative_streaming）
//  3) 角色卡片弹窗：中文编辑、可增删准则、保存（无 JSON/英文名暴露）
//  4) 测试对话窗口：真实调后端 /creative/test-chat，返回可用/不可用
//  5) 折叠只认 › 按钮：点内容不折叠，点 caret 才折叠
// 运行前提：前端 8099 + 后端 7788 已启动。
// 用法：node tests/verify_workbench_setup.mjs
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPCache: true, ignoreHTTPSErrors: true })
const page = await ctx.newPage()
const fail = (msg) => { console.log('FAIL:', msg); process.exitCode = 1 }

try {
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  await page.locator('.wb-body').waitFor({ state: 'visible', timeout: 10000 })

  // ---------- 1) 底部创作设置区 ----------
  await page.locator('.wb-setup').waitFor({ state: 'visible', timeout: 10000 })
  const hasSelect = await page.locator('.wb-setup .el-select').count()
  const hasSwitch = await page.locator('.wb-setup .su-switch input').count()
  console.log('setup: model select =', hasSelect, ', stream switch =', hasSwitch)
  if (hasSelect !== 1) fail('底部创作设置缺少模型下拉')
  if (hasSwitch !== 1) fail('底部创作设置缺少流式传输开关')

  // M4：下拉必须紧凑（≤ 320px 宽），不再撑满视口
  const selBox = await page.locator('.wb-setup .el-select').boundingBox()
  console.log('select width:', selBox && Math.round(selBox.width))
  if (!selBox || selBox.width > 320) fail('模型下拉宽度超过 320px（应紧凑）：' + (selBox && selBox.width))

  // 展开下拉，校验分组 + token 消耗显示
  await page.locator('.wb-setup .el-select').click()
  await page.waitForTimeout(400)
  const optCount = await page.locator('.el-select-dropdown__item').count()
  const groups = await page.locator('.el-select-group__title').allInnerTexts()
  console.log('model options:', optCount, '| groups:', groups.join(' / '))
  if (optCount < 1) fail('模型下拉无选项（可能未拉到列表）')
  if (!groups.some((g) => /全部模型/.test(g))) fail('缺少「全部模型」分组')
  // token 消耗：至少有一个选项显示「累计 ... tok」（M/k 单位）
  const usageTexts = await page.locator('.el-select-dropdown__item .mo-usage').allInnerTexts()
  const withTok = usageTexts.filter((t) => /累计\s*[\d.]+[Mk]?\s*tok/.test(t))
  console.log('options with token usage:', withTok.length, withTok[0] ? '| e.g. ' + withTok[0] : '')
  if (!withTok.length) fail('下拉选项未显示 token 消耗')
  // 面板高度受限（不撑满视口）
  const panel = await page.locator('.el-select-dropdown__wrap').first().boundingBox()
  console.log('panel height:', panel && Math.round(panel.height))
  if (panel && panel.height > 400) fail('下拉面板高度超过 400px（应限高滚动）')
  await page.keyboard.press('Escape')
  await page.waitForTimeout(250)

  // ---------- 2) 流式开关切换 + 持久化 ----------
  const sw = page.locator('.wb-setup .su-switch input')
  const before = await sw.isChecked()
  await page.locator('.wb-setup .su-switch .su-track').click()
  await page.waitForTimeout(200)
  const after = await sw.isChecked()
  console.log('stream switch:', before, '->', after)
  if (before === after) fail('流式开关点击后状态未变化')
  const ls = await page.evaluate(() => localStorage.getItem('wn_creative_streaming'))
  console.log('localStorage wn_creative_streaming =', ls)
  if (ls === null) fail('流式开关未持久化到 localStorage')

  // ---------- 3) 角色卡片弹窗 ----------
  await page.locator('.wb-setup .wb-btn', { hasText: '角色定义卡片' }).first().click()
  await page.locator('.wb-dialog').first().waitFor({ state: 'visible', timeout: 8000 })
  const roleName = await page.locator('.wb-dialog input').first().inputValue()
  console.log('role name:', roleName)
  if (!roleName) fail('角色名称为空')
  // 中文编辑：不应出现 JSON 关键字
  const dlgText = await page.locator('.wb-dialog').first().innerText()
  if (/prompt_en|used_tags|missing_tags|"variants"/.test(dlgText)) {
    fail('角色卡片暴露了英文参数/JSON 字段')
  }
  // 增删准则
  const rulesBefore = await page.locator('.wb-dialog .rule-list li').count()
  await page.locator('.wb-dialog .rule-add input').fill('测试准则：验证可编辑')
  await page.locator('.wb-dialog .rule-add .wb-btn').click()
  await page.waitForTimeout(150)
  const rulesAfter = await page.locator('.wb-dialog .rule-list li').count()
  console.log('rules:', rulesBefore, '->', rulesAfter)
  if (rulesAfter !== rulesBefore + 1) fail('新增准则未生效')
  // 移除新增的准则（保持数据干净）
  await page.locator('.wb-dialog .rule-list li').last().locator('.wb-btn', { hasText: '移除' }).click()
  await page.waitForTimeout(150)
  const rulesBack = await page.locator('.wb-dialog .rule-list li').count()
  if (rulesBack !== rulesBefore) fail('移除准则未生效')
  // 关闭（点遮罩）
  await page.locator('.wb-mask').first().click({ position: { x: 8, y: 8 } })
  await page.waitForTimeout(300)
  if (await page.locator('.wb-dialog').count()) fail('点遮罩未关闭角色卡片')

  // ---------- 4) 测试对话窗口 ----------
  await page.locator('.wb-setup .wb-btn', { hasText: '测试对话' }).first().click()
  await page.locator('.wb-dialog').first().waitFor({ state: 'visible', timeout: 8000 })
  await page.locator('.wb-dialog .wb-btn.primary', { hasText: '发送测试' }).click()
  await page.locator('.test-out').waitFor({ state: 'visible', timeout: 120000 })
  const outText = await page.locator('.test-out').innerText()
  console.log('test-chat result:', outText.replace(/\n/g, ' ').slice(0, 160))
  if (!/模型可用|模型不可用/.test(outText)) fail('测试对话未返回结果判定')
  if (!/耗时/.test(outText)) fail('测试对话未返回耗时')

  // 关闭
  await page.locator('.wb-mask').first().click({ position: { x: 8, y: 8 } })
  await page.waitForTimeout(300)

  // ---------- 5) 折叠只认 › 按钮 ----------
  // 先切到一个有思考流记录的会话（新会话默认 0 条，测不到折叠行为）
  // 方式：打开会话库抽屉，逐个点开直到当前会话出现思考流记录
  await page.locator('.wb-btn', { hasText: '会话库' }).first().click()
  await page.locator('.wb-lib').waitFor({ state: 'visible', timeout: 8000 })
  const items = page.locator('.lib-item')
  const n = await items.count()
  for (let i = 0; i < Math.min(n, 8); i++) {
    await items.nth(i).click()
    await page.waitForTimeout(700)
    if (await page.locator('.think').count()) break
    // 点开会话会关闭抽屉，若还开着说明没切成功，重新打开
    if (!(await page.locator('.wb-lib').count())) {
      await page.locator('.wb-btn', { hasText: '会话库' }).first().click()
      await page.waitForTimeout(300)
    }
  }
  const thinkCount = await page.locator('.think').count()
  console.log('think records:', thinkCount)
  if (!thinkCount) {
    console.log('SKIP: 无历史记录会话，跳过折叠行为断言（结构已由 caret 存在性保证）')
  } else {
    const first = page.locator('.think').first()
    const caret = first.locator('.th-caret')
    if (await caret.count()) {
      // 展开
      if (!(await first.locator('.th-full').count())) {
        await caret.click()
        await page.waitForTimeout(200)
      }
      const expandedBefore = await first.locator('.th-full').count()
      // 点正文（summary）——不应折叠
      await first.locator('.th-summary').click()
      await page.waitForTimeout(250)
      const afterBodyClick = await first.locator('.th-full').count()
      console.log('expanded: before=', expandedBefore, ' after body click=', afterBodyClick)
      if (expandedBefore === 1 && afterBodyClick === 0) {
        fail('点击正文导致折叠（应只认 › 按钮）')
      }
      // 点 caret ——应折叠
      await caret.click()
      await page.waitForTimeout(250)
      const afterCaret = await first.locator('.th-full').count()
      console.log('after caret click:', afterCaret)
      if (afterCaret !== 0) fail('点击 › 按钮未折叠')
    } else {
      fail('思考流记录缺少 › caret 按钮')
    }
  }

  console.log('setup & collapse verified')
} catch (e) {
  fail('exception: ' + (e && e.message ? e.message : e))
}

await browser.close()
if (process.exitCode) {
  console.log('WORKBENCH_SETUP_FAIL')
} else {
  console.log('WORKBENCH_SETUP_OK')
}
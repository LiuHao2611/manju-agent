// P1 资产初始化 · 第四波 UI 重构端到端验证（2026-09-18）
// ① 角色编辑弹窗移除「参考图集（Lock 锁定）」区块（一键生成/重新生成/强制/并行）；
// ② 右侧参考图生成面板完善：新增「生成目标」选择器（全部 / 指定单资产），迁移角色卡单资产生成能力；
// ③ 左侧「从剧本提取资产」ops 阶段收起为窄触发器（不占页面宽度，方便展示资产），点击展开完整栏；
// ④ ops 阶段中间详细剧本隐藏，经左侧栏「📖 查看扩写与九域（只读）」按钮弹窗只读唤出。
// 运行前提：前端 8099 + 后端 7788；项目 4636d5b7 处于资产运营阶段。
// 用法：node tests/verify_ops_consolidate.mjs
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const PID = '4636d5b7-5ed0-428c-b3f7-d623d69c6ab2'
const URL = `${BASE}/projects/${PID}/assets`

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPSErrors: true })
const page = await ctx.newPage()
let failed = 0
const check = (name, cond) => { console.log((cond ? 'PASS ' : 'FAIL ') + name); if (!cond) failed++ }

try {
  await page.goto(URL, { waitUntil: 'networkidle' })
  await page.waitForTimeout(1500)

  // ① 左侧 ops 默认收起：窄触发器可见，完整栏不渲染（不占页面宽度）
  const trigger = await page.locator('.aside-trigger').count()
  check('左侧收起触发器可见', trigger > 0)
  const panelHidden = (await page.locator('.extract-panel').count()) === 0
  check('收起时完整栏不渲染', panelHidden)
  const mainW1 = await page.locator('.assets-main').evaluate((el) => el.getBoundingClientRect().width)

  // ② 中间详细剧本在 ops 阶段隐藏
  const dpHidden = (await page.locator('.detailed-panel').count()) === 0
  check('ops 阶段详细剧本隐藏', dpHidden)

  // ③ 右侧面板：生成目标胶囊选择器存在（2026-09-18 下拉框 → 胶囊多选，默认全选）
  const rqTarget = await page.locator('.rq-chips .rq-chip').count()
  check('右侧生成目标胶囊存在', rqTarget >= 2)
  check('「全部资产」胶囊默认全选', (await page.locator('.rq-chip-all.on').count()) === 1)
  const chipTxts = await page.locator('.rq-chip').allInnerTexts()
  console.log('  目标胶囊:', chipTxts.map((t) => t.trim()).join(' | '))

  // ④ 点触发器（同一个按钮）展开：箭头变 ◀、完整栏 + ops-summary
  const arrowBefore = await page.locator('.aside-trigger .at-arrow').innerText()
  check('收起态箭头为 ▶（点击展开）', arrowBefore.trim() === '▶')
  await page.locator('.aside-trigger').click()
  await page.waitForTimeout(400)
  check('展开后完整栏可见', (await page.locator('.extract-panel').count()) > 0)
  check('展开后步骤条可见', (await page.locator('.extract-panel .stage-stepper').count()) > 0)
  check('展开后 ops-summary 可见', (await page.locator('.ops-summary').count()) > 0)
  const arrowAfter = await page.locator('.aside-trigger .at-arrow').innerText()
  check('展开态箭头为 ◀（同一按钮点击收起）', arrowAfter.trim() === '◀')
  const mainW2 = await page.locator('.assets-main').evaluate((el) => el.getBoundingClientRect().width)
  console.log('  中间区宽度：收起', Math.round(mainW1), 'px → 展开', Math.round(mainW2), 'px')
  check('收起时中间区更宽（让位资产展示）', mainW1 > mainW2)

  // ⑤ 查看扩写与九域（只读）弹窗
  await page.locator('.ops-summary button', { hasText: '查看扩写与九域' }).first().click()
  await page.waitForTimeout(500)
  check('只读弹窗打开', (await page.locator('.story-view').count()) > 0)
  check('弹窗含九域九宫格', (await page.locator('.story-view .nine-grid .nine-card').count()) > 0)
  const svTitle = await page.locator('.story-view h3').innerText()
  console.log('  弹窗标题:', svTitle)
  await page.locator('.story-view .modal-acts button', { hasText: '关闭' }).click()
  await page.waitForTimeout(300)
  check('弹窗关闭', (await page.locator('.story-view').count()) === 0)

  // ⑥ 再点同一按钮（◀）→ 回到收起态：完整栏消失、箭头回 ▶
  await page.locator('.aside-trigger').click()
  await page.waitForTimeout(400)
  check('折叠后完整栏消失', (await page.locator('.extract-panel').count()) === 0)
  const arrowBack = await page.locator('.aside-trigger .at-arrow').innerText()
  check('折叠后箭头回 ▶', arrowBack.trim() === '▶')

  // ⑦ 右侧生成目标（胶囊多选，默认全选）：取消一个资产 → 数量减一；点「全部资产」恢复
  const chipAll = page.locator('.rq-chip-all')
  const assetChips = page.locator('.rq-chip:not(.rq-chip-all)')
  const n = await assetChips.count()
  console.log('  资产胶囊数:', n)
  if (n > 1) {
    await assetChips.nth(0).click()
    await page.waitForTimeout(400)
    const btnText1 = await page.locator('.ref-queue-panel .rgp-top .el-button').first().innerText()
    console.log('  取消一个后按钮:', btnText1.replace(/\s+/g, ' ').trim())
    check('取消一个资产 → 按钮数量减一', btnText1.includes((n - 1) + ' 个资产'))
    await chipAll.click()
    await page.waitForTimeout(400)
    const btnTextAll = await page.locator('.ref-queue-panel .rgp-top .el-button').first().innerText()
    console.log('  恢复全选后按钮:', btnTextAll.replace(/\s+/g, ' ').trim())
    check('恢复全选 → 按钮显示全部数量', btnTextAll.includes(n + ' 个资产'))
  } else {
    console.log('  WARN: 无资产可多选，跳过目标切换验证')
  }

  // ⑧ 打开角色编辑弹窗 → 断言无「参考图集」区块（点卡片 info 区，避开缩略图预览拦截；排除「＋ 新建」占位卡）
  const firstCardInfo = page.locator('.ops-main .asset-card:not(.asset-add-card) .info').first()
  if (await firstCardInfo.count()) {
    await firstCardInfo.click()
    await page.waitForTimeout(800)
    const refBlock = await page.locator('.re-refset').count()
    check('角色编辑弹窗无参考图集区块', refBlock === 0)
    const refBtn = await page.locator('.re-refset button, .re-refset .el-button', { hasText: '参考图' }).count()
    check('角色编辑弹窗无一键生成参考图按钮', refBtn === 0)
    const stillEditor = await page.locator('.re-idcard-title').count()
    check('弹窗仍在（身份卡区块保留）', stillEditor > 0)
    await page.keyboard.press('Escape').catch(() => {})
  } else {
    console.log('  WARN: 无资产卡可打开编辑弹窗，跳过 ⑧')
  }

  await page.screenshot({ path: 'D:/AI/manju_agent/.tmp/ops_consolidate.png' })
} catch (e) {
  failed++
  console.log('EXCEPTION:', e && e.message ? e.message : e)
}

await browser.close()
console.log(failed ? 'OPS_CONSOLIDATE_FAIL (' + failed + ')' : 'OPS_CONSOLIDATE_OK')
process.exitCode = failed ? 1 : 0

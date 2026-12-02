// 验证：计划导入弹窗（2026-09-22 简化版 · 三区块自由布局，不强制步骤顺序）
//
// 用户需求（最新）：不用控制步骤，默认有保存好的模板，用的时候下载即可，要调整时编辑保存；
// 导入和生成计划也一样自由，只有后台逻辑强关联，前台不严格限制顺序。
// 同时回归此前已修好的潜在 bug（无创性）：
//   ① 抽屉脚部 downloadEmptyPlanTemplate 引用但曾未定义（点击抛 ReferenceError）—— 现点击须真实触发下载；
//   ② onPlanDrop 曾未定义（拖拽导入静默失效）—— 区块② 拖拽区仍在；
//   ③ 参数模板抽屉入口保留可正常开关。
//
// 红线：测试绝不点击「▶ 生成计划（立即下发）」与「💾 存为草稿计划」——那会向真实队列下发任务/写草稿。
//
// 运行：node tests/verify_qq_import_wizard.mjs   （默认打 8099，可用 BASE=... 覆盖）
// 注意：不能用 waitUntil:'networkidle'（HardwareMonitor 1s 轮询永不空闲）。
import { chromium } from 'playwright'
import { writeFileSync, mkdirSync } from 'fs'

const BASE = process.env.BASE || 'http://127.0.0.1:8099'
const PASS = [], FAIL = []
const check = (name, ok, extra = '') => {
  console.log(`${ok ? '  PASS' : '  FAIL'}  ${name}${extra ? ' — ' + extra : ''}`)
  ;(ok ? PASS : FAIL).push(name)
}
const fatalErrors = []

mkdirSync('tests/_artifacts', { recursive: true })
mkdirSync('.tmp/vite', { recursive: true })
// 造两个导入样本：无效（1 条缺提示词）/ 有效（2 条全带提示词）
writeFileSync('.tmp/wiz_bad.json', JSON.stringify([
  { '序号': 1, '正面提示词': '', '宽': 1024, '高': 1440 },
], null, 2))
writeFileSync('.tmp/wiz_good.json', JSON.stringify([
  { '序号': 1, '图片名称': 'wizard_a', '正面提示词': 'a crimson sunset over silent harbor, cinematic', '宽': 1024, '高': 1440 },
  { '序号': 2, '图片名称': 'wizard_b', '正面提示词': 'neon alley after rain, reflective puddles', '宽': 1024, '高': 1440 },
], null, 2))
// 30 条样本（复刻用户实际场景：大批量导入时条目预览内部滚动、弹窗整体不滚动）
writeFileSync('.tmp/wiz_many.json', JSON.stringify(Array.from({ length: 30 }, (_, i) => ({
  '序号': i + 1, '图片名称': `many_${i + 1}`, '正面提示词': `batch prompt ${i + 1}, cinematic light`, '宽': 1024, '高': 1440,
})), null, 2))

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 960 } })
page.on('pageerror', (e) => fatalErrors.push(String(e)))

try {
  await page.goto(BASE + '/qq-bridge', { waitUntil: 'domcontentloaded', timeout: 30000 })
  await page.waitForSelector('.qq-panel', { timeout: 15000 })
  await page.locator('.qq-tabs button', { hasText: '任务中心' }).first().click()
  await page.waitForSelector('.qq-tc', { timeout: 10000 })

  // 选一个非默认生图模板（本地通道），验证区块③ chip 显示中文名而非 tpl_ 原始 id
  // 注意：本版 Element Plus 的 el-select 无 <input placeholder>，占位文本是 .el-select__placeholder span，
  //       因此按可见文本「模板：默认」定位 select 根节点再点击。
  let tplSelected = ''
  try {
    const tsel = page.locator('.tc-el-sel', { hasText: '模板：默认' }).first()
    await tsel.click({ timeout: 4000 })
    const opt = page.locator('.qq-select-dropdown .el-select-dropdown__item:visible').nth(1)
    await opt.waitFor({ timeout: 5000 })
    tplSelected = (await opt.textContent()).trim()
    await opt.click()
    check('可选到非默认生图模板（模板库可用）', tplSelected.length > 0, tplSelected)
  } catch (_) {
    check('可选到非默认生图模板（模板库可用）', false, '未取到模板列表（检查 7788 模板库）')
  }

  // 打开弹窗（不强制步骤，默认三区块同屏）
  await page.locator('.tc-plan-file', { hasText: '导入 / 导出计划' }).first().click()
  await page.waitForSelector('.tc-import-box', { timeout: 8000 })
  check('打开「导入 / 导出计划」弹出导入弹窗', true)

  // 三个区块同屏（① 参数模板 / ② 导入计划 / ③ 生成计划）
  const secCount = await page.locator('.tc-import-sec').count()
  check('弹窗含 ① 参数模板 / ② 导入计划 / ③ 生成计划 三个区块', secCount === 3, secCount + ' 个')

  // 横向布局（2026-09-22 二次调整）：②③并排 + 弹窗内容不出现纵向滚动
  check('② 导入计划 / ③ 生成计划 并排横排（tc-wiz-bottom）', await page.locator('.tc-wiz-bottom .tc-import-sec').count() === 2)
  const noScroll = await page.$eval('.tc-import-box', (el) => el.scrollHeight <= el.clientHeight + 2)
  check('弹窗内容无纵向滚动（scrollHeight ≤ clientHeight）', noScroll)

  // 区块①：保存 + 下载按钮并存（前台自由，不需要逐步导航）
  const hasSave = await page.locator('.tc-import-sec button', { hasText: '保存模板到 bridge' }).count()
  const hasDl = await page.locator('.tc-import-sec button', { hasText: '下载计划模板' }).count()
  check('区块① 含「保存模板到 bridge」按钮', hasSave === 1)
  check('区块① 含「下载计划模板」按钮（旧版该函数曾未定义）', hasDl === 1)

  // 区块①：本地/在线 模板切换 + 完整配置抽屉入口保留
  const hasLocal = await page.locator('.tc-import-sec .tc-radio', { hasText: '本地生图参数' }).count()
  const hasOnline = await page.locator('.tc-import-sec .tc-radio', { hasText: '在线生图参数' }).count()
  check('区块① 可切 本地/在线 参数模板', hasLocal === 1 && hasOnline === 1)
  const hasDrawerBtn = await page.locator('.tc-import-sec button', { hasText: '完整配置抽屉' }).count()
  check('区块① 「完整配置抽屉」入口保留（无创性）', hasDrawerBtn === 1)

  // 区块①：参数模板表单渲染（消费 8080 配置）
  await page.waitForFunction(() => document.querySelectorAll('.tc-import-sec .tc-cfg-row').length > 0, null, { timeout: 10000 })
    .then(() => check('区块① 内嵌参数模板表单渲染（消费 8080 配置）', true))
    .catch(() => check('区块① 内嵌参数模板表单渲染（消费 8080 配置）', false, '配置字段未渲染（8080 未连？）'))

  // 区块①：下载真实触发（修复 downloadEmptyPlanTemplate 未定义）
  const dlPromise = page.waitForEvent('download', { timeout: 8000 })
  await page.locator('.tc-import-sec button', { hasText: '下载计划模板' }).click()
  const dl = await dlPromise
  check('区块① 「下载计划模板」真实触发下载', /\.json$/.test(dl.suggestedFilename()), dl.suggestedFilename())

  // 区块②：拖拽区 + 文件选择（onPlanDrop 修复后拖拽区仍存在）
  const hasDrop = await page.locator('.tc-import-sec .tc-drop-zone').count()
  const hasFileInput = await page.locator('.tc-import-sec .tc-drop-zone input[type=file]').count()
  check('区块② 含拖拽导入区（onPlanDrop 修复后保留）', hasDrop === 1)
  check('区块② 含文件选择输入', hasFileInput === 1)

  // 导入无效样本：缺提示词 → 明确提示
  await page.locator('.tc-import-sec .tc-drop-zone input[type=file]').setInputFiles('.tmp/wiz_bad.json')
  await page.waitForFunction(() => /已解析/.test(document.querySelector('.tc-wiz-ok')?.textContent || ''), null, { timeout: 8000 })
  const badTxt = await page.locator('.tc-wiz-ok').textContent()
  check('导入缺提示词样本 → 明确提示需补填', /1 条缺「正面提示词」/.test(badTxt), badTxt.trim())

  // 导入有效样本：全部有效 → 解析结果置顶 + 条目预览 + ③ 高亮引导 + 拖拽区收窄
  await page.locator('.tc-import-sec .tc-drop-zone input[type=file]').setInputFiles('.tmp/wiz_good.json')
  await page.waitForFunction(() => /全部有效/.test(document.querySelector('.tc-wiz-ok')?.textContent || ''), null, { timeout: 8000 })
  const okTxt = await page.locator('.tc-wiz-ok').textContent()
  check('导入有效样本 → 已解析 2 条全部有效', /已解析 2 条/.test(okTxt) && /全部有效/.test(okTxt), okTxt.trim())
  check('导入的计划条目预览展示在弹窗内（2 行）', await page.locator('.tc-import-item').count() === 2)
  check('解析结果置顶于拖拽区之前（不沉底）', await page.$eval('.tc-import-sec.tc-sec-import', (el) => {
    const ok = el.querySelector('.tc-wiz-ok'); const dz = el.querySelector('.tc-drop-zone')
    return !!(ok && dz && (ok.compareDocumentPosition(dz) & Node.DOCUMENT_POSITION_FOLLOWING))
  }))
  check('导入就绪后 ③ 生成计划高亮引导（ready）', await page.$eval('.tc-sec-gen', (el) => el.classList.contains('ready')))
  check('已导入后拖拽区收窄为重新导入条（mini）', await page.$eval('.tc-drop-zone', (el) => el.classList.contains('mini')))
  await page.screenshot({ path: 'tests/_artifacts/wiz_imported.png' })

  // 大批量导入（30 条，复刻用户场景）：预览内部滚动、弹窗整体仍无纵向滚动
  await page.locator('.tc-import-sec .tc-drop-zone input[type=file]').setInputFiles('.tmp/wiz_many.json')
  await page.waitForFunction(() => document.querySelectorAll('.tc-import-item').length === 30, null, { timeout: 8000 })
  check('30 条批量导入 → 条目预览 30 行', await page.locator('.tc-import-item').count() === 30)
  const listScrolls = await page.$eval('.tc-import-items', (el) => el.scrollHeight > el.clientHeight)
  const noScroll30 = await page.$eval('.tc-import-box', (el) => el.scrollHeight <= el.clientHeight + 2)
  check('30 条时预览列表内部滚动、弹窗整体仍不滚动', listScrolls && noScroll30, `list内滚=${listScrolls} 弹窗无滚=${noScroll30}`)
  await page.screenshot({ path: 'tests/_artifacts/wiz_many_preview.png' })

  // 区块③：汇总 chips（条数/通道/模板）+ 两个出口按钮（绝不点击，红线）
  const chips = await page.locator('.tc-import-sec .tc-wiz-chip').allTextContents()
  check('区块③ 汇总 chips（条数/通道/模板 ≥3）', chips.length >= 3 && chips.join().includes('条计划') && chips.join().includes('执行通道'), chips.join(' | '))
  if (tplSelected) {
    const tplChip = chips.find((c) => c.includes('模板：')) || ''
    check('模板 chip 显示中文名而非 tpl_ id', tplChip.includes(tplSelected) && !/tpl_[0-9a-f]/.test(tplChip), tplChip.trim())
  }
  const hasSave2 = await page.locator('.tc-import-sec button', { hasText: '存为草稿计划' }).count()
  const hasRun = await page.locator('.tc-import-sec button', { hasText: '生成计划（立即下发）' }).count()
  check('区块③ 有「存为草稿计划」与「生成计划（立即下发）」两个出口', hasSave2 === 1 && hasRun === 1)
  await page.screenshot({ path: 'tests/_artifacts/wiz_generate.png' })

  // 原抽屉功能保留：从区块①打开完整配置抽屉并关闭（无创性回归）
  await page.locator('.tc-import-sec button', { hasText: '完整配置抽屉' }).click()
  await page.waitForSelector('.tc-drawer.open', { timeout: 5000 })
    .then(() => check('原「参数模板抽屉」可正常打开（旧功能未破坏）', true))
    .catch(() => check('原「参数模板抽屉」可正常打开（旧功能未破坏）', false))
  await page.locator('.tc-drawer-head button', { hasText: '✕' }).click()

  // 关闭弹窗
  await page.locator('.tc-import-head button', { hasText: '✕' }).click()
  check('弹窗可正常关闭', await page.locator('.tc-import-box').count() === 0)

  // 主面板不再重复展示 t2i 条目预览（2026-09-22 五次调整：预览只保留在弹窗内）
  check('主面板不再展示 t2i 条目预览（planItems 已加载 30 条但无 .tc-plan-preview）',
    await page.locator('.tc-plan-preview').count() === 0)
  await page.screenshot({ path: 'tests/_artifacts/wiz_main_panel_no_preview.png' })

  const fatal = fatalErrors.filter((m) => !/Failed to load resource|ERR_/i.test(m))
  check('页面无 JS 致命错误（含旧版缺失函数类 ReferenceError）', fatal.length === 0, fatal.slice(0, 2).join(' | '))
} catch (e) {
  console.log('\n[EXCEPTION]', e.message)
  try { await page.screenshot({ path: 'tests/_artifacts/wiz_exception.png' }) } catch (_) {}
  FAIL.push('异常中断：' + e.message)
} finally {
  await browser.close()
}
console.log(`\n${FAIL.length ? '❌ 未通过' : '✅ 全部通过'}  PASS=${PASS.length} FAIL=${FAIL.length}`)
process.exit(FAIL.length ? 1 : 0)

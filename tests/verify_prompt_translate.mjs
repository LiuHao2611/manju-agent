// 提示词编辑栏 + 多引擎翻译 无头 UI 验证（2026-09-21）
// 设计变更（Request 3）：常驻页极简，仅保留「清空」按钮 + 右下角放大图标；
//   翻译 / 加权重 / 撤销翻译 / 采用译文 全部收进放大弹窗（PromptZoomDialog）。
// 验证点：
//  V1 常驻页极简：.pt-tools 仅 1 个按钮且为「清空」；存在放大图标 .pt-zoom-fab
//  V2 放大图标打开弹窗：出现 3 个快捷词组 chips + 「⚡翻译并采用」按钮
//  V3 弹窗内翻译并采用：左栏被译文替换，引擎徽标出现，出现「↶ 撤销采用」
//  V4 撤销采用：恢复原文（中文）
//  V5 弹窗内选中加权重：选中文字变 (word:1.1)
//  V6 弹窗内清空：原文 + 译文一起清空
//  V7 无 page error / 非预期 console error
import { launchChromium } from './launch_chromium_safe.mjs'

const BASE = 'http://127.0.0.1:8099'
const results = []
const consoleErrors = []
function check(name, cond, extra = '') {
  results.push({ name, ok: !!cond, extra })
  console.log((cond ? 'PASS' : 'FAIL') + ' | ' + name + (extra ? ' | ' + extra : ''))
}

const { browser, ctx } = await launchChromium({ label: 'prompt_tr' })
const page = await ctx.newPage()
page.on('pageerror', (e) => consoleErrors.push('pageerror: ' + e.message))
page.on('console', (m) => {
  if (m.type() === 'error') consoleErrors.push('console: ' + m.text())
})

try {
  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.prompt-box', { timeout: 15000 })
  const box = page.locator('.prompt-box').first()
  const ta = box.locator('textarea.pt-area')

  // V1 常驻页极简：工具条只有「清空」，且存在放大图标
  const toolBtns = box.locator('.pt-tools > button.pt-tool')
  const toolCount = await toolBtns.count()
  const clearBtn = box.getByRole('button', { name: '清空' })
  const fab = box.locator('.pt-zoom-fab')
  check('V1 常驻页极简（仅 1 个清空按钮 + 放大图标）',
    toolCount === 1 && (await clearBtn.count()) && (await fab.count()),
    'tools=' + toolCount + ' clear=' + (await clearBtn.count()) + ' fab=' + (await fab.count()))

  // V2 放大图标打开弹窗
  await ta.fill('夕阳下的少女拿着老式数码相机')
  await fab.click()
  await page.waitForSelector('.pz-box', { timeout: 5000 })
  const chips = page.locator('.pz-chip')
  const btnQuick = page.locator('.pz-arrow.quick')
  check('V2 弹窗打开 + 3 快捷词组 + 翻译并采用按钮',
    (await chips.count()) === 3 && (await btnQuick.count()) === 1,
    'chips=' + (await chips.count()))

  // V3 弹窗内翻译并采用
  const pzTa = page.locator('.pz-box textarea.pz-area').first()
  await btnQuick.click()
  await page.waitForFunction(() => {
    const els = document.querySelectorAll('.pz-box textarea.pz-area')
    return els[0] && /^[A-Za-z(]/.test(els[0].value)
  }, { timeout: 60000 })
  const adopted = await pzTa.inputValue()
  check('V3a 翻译并采用（左栏被译文替换）', /girl|sunset|camera|digital/i.test(adopted), adopted.slice(0, 80))
  const badge = page.locator('.pz-engine')
  check('V3b 引擎徽标出现', (await badge.count()) > 0, (await badge.count()) ? (await badge.textContent()) : '')
  const btnUndoAdopt = page.locator('.pz-arrow.back', { hasText: '撤销采用' })
  check('V3c 撤销采用按钮可用', (await btnUndoAdopt.count()) > 0 && (await btnUndoAdopt.isEnabled()))

  // V4 撤销采用
  await btnUndoAdopt.click()
  const afterUndo = await pzTa.inputValue()
  check('V4 撤销采用恢复原文', afterUndo.includes('夕阳'), afterUndo.slice(0, 60))

  // V5 弹窗内选中加权重
  await pzTa.fill('masterpiece, cyberpunk')
  await pzTa.evaluate((el) => {
    el.focus()
    el.setSelectionRange(0, 11) // 选中 "masterpiece"
    el.dispatchEvent(new Event('select', { bubbles: true }))
  })
  await page.waitForTimeout(150)
  const btnWeight = page.locator('.pz-acts button', { hasText: '加权重' })
  await btnWeight.click()
  const weighted = await pzTa.inputValue()
  check('V5 选中加权重 (word:1.1)', /^\(masterpiece:1\.1\), cyberpunk$/.test(weighted), weighted)

  // V6 弹窗内清空
  const btnClearPz = page.locator('.pz-acts button', { hasText: '清空' })
  await btnClearPz.click()
  const pzTaAfter = await pzTa.inputValue()
  const pzResult = page.locator('.pz-box textarea.pz-area').nth(1)
  const resultAfter = await pzResult.inputValue()
  check('V6 弹窗清空（原文+译文皆空）', pzTaAfter.length === 0 && resultAfter.length === 0,
    'left=' + pzTaAfter.length + ' right=' + resultAfter.length)

  // 关闭弹窗，回到常驻页，确认清空已同步回来源框
  await page.locator('.pz-btn.primary', { hasText: '完成' }).click()
  await page.waitForTimeout(200)
  const backVal = await ta.inputValue()
  check('V6b 清空已同步回来源框', backVal.length === 0, 'srcLen=' + backVal.length)

  // V7 页面错误
  const realErrors = consoleErrors.filter((e) => !e.includes('favicon') && !e.includes('net::ERR'))
  check('V7 无 page error / 非预期 console error', realErrors.length === 0, realErrors.slice(0, 3).join(' ; '))
} catch (e) {
  check('EXCEPTION', false, e.message)
} finally {
  await browser.close()
}

const fails = results.filter((r) => !r.ok)
console.log('SUMMARY: ' + (results.length - fails.length) + '/' + results.length + ' passed')
process.exit(fails.length ? 1 : 0)
